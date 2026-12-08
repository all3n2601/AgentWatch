"""run.py and probe.py: the web-deploy driver. gcloud, the HTTP check and the clock are injected,
so no test touches a network (a local loopback server is used once), a gcloud binary, a real
project or a real sleep."""

import copy
import importlib.util
import json
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOLDER))
import probe

spec = importlib.util.spec_from_file_location("web_run_driver", FOLDER / "run.py")
driver = importlib.util.module_from_spec(spec)
sys.modules["web_run_driver"] = driver
spec.loader.exec_module(driver)

GcloudError = driver.GcloudError
FetchResponse = probe.FetchResponse

PROJECT = "agentwatch-test"
REGION = "us-central1"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
SHA12 = COMMIT[:12]
OLD_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
OLD_SHA12 = OLD_COMMIT[:12]
RUN_URL = "https://github.example.test/runs/42"
ENV = {
    "GCP_PROJECT_ID": PROJECT,
    "GCP_LOCATION": REGION,
    "RUN_URL": RUN_URL,
    "GITHUB_RUN_ID": "42",
}
SERVICE = "agentwatch-web"
IMAGE_REPOSITORY = f"{REGION}-docker.pkg.dev/{PROJECT}/agentwatch-images/web"
DIGEST = "sha256:" + "ab" * 32
PREVIOUS_REVISION = "agentwatch-web-00003-t5t"
NEW_REVISION = "agentwatch-web-00004-xyz"
SERVICE_URL = "https://agentwatch-web-wpszzd7ura-uc.a.run.app"
TAGGED_URL = f"https://w-{SHA12}---agentwatch-web-wpszzd7ura-uc.a.run.app"
SECRET = "ghp_" + "A1b2C3d4E5" * 3  # a credential-shaped value that must never reach an output
MUTATING = ("builds submit", "run deploy", "run services update-traffic")

HEALTHY_LOGIN = FetchResponse(200, None, "<html><title>Sign in - AgentWatch</title></html>")
HEALTHY_ROOT = FetchResponse(200, None, "<html><main data-landing>Landing</main></html>")
HEALTHY_GUARDED = FetchResponse(307, "/login", "/login")
UNHEALTHY = FetchResponse(503, None, "Service Unavailable")


def service_description(
    *, serving: str | None = PREVIOUS_REVISION, auth: str | None = None, tags=()
) -> dict:
    env = [
        {"name": "AGENTWATCH_API_URL", "value": "https://worker.example.test"},
        {"name": "AGENTWATCH_WEB_PUBLIC_URL", "value": SERVICE_URL},
    ]
    if auth is not None:
        env.append({"name": "AGENTWATCH_WEB_AUTH", "value": auth})
    traffic = [{"revisionName": serving, "percent": 100}] if serving else []
    traffic += [{"revisionName": r, "percent": 0, "tag": t, "url": u} for r, t, u in tags]
    return {
        "metadata": {"name": SERVICE},
        "spec": {"template": {"spec": {"containers": [{"env": env}]}}},
        "status": {"url": SERVICE_URL, "traffic": traffic},
    }


class FakeGcloud:
    """A recording `Runner` that answers like gcloud and applies deploys to its service."""

    def __init__(
        self,
        *,
        service: dict | None = None,
        previous_labels: Mapping[str, str] | None = None,
        build_json: dict | None = None,
        fail: Mapping[str, str] | None = None,
        traffic_readable_after_shift_fault: bool = True,
        shift_error_applies: bool = False,
    ) -> None:
        self.service = copy.deepcopy(service if service is not None else service_description())
        self.revision_labels = {PREVIOUS_REVISION: dict(previous_labels or {})}
        self.build_json = (
            build_json
            if build_json is not None
            else {
                "id": "build-123",
                "status": "SUCCESS",
                "results": {
                    "images": [
                        {"name": f"{IMAGE_REPOSITORY}:{SHA12}", "digest": DIGEST},
                        {"name": f"{IMAGE_REPOSITORY}:latest", "digest": DIGEST},
                    ]
                },
            }
        )
        self.fail = dict(fail or {})
        self.traffic_readable_after_shift_fault = traffic_readable_after_shift_fault
        self.shift_error_applies = shift_error_applies
        self.shift_failed = False
        self.calls: list[list[str]] = []
        self.pending_tag = ""

    def kind(self, command: Sequence[str]) -> str:
        if command[1] != "run":
            return " ".join(command[1:3])
        return "run deploy" if command[2] == "deploy" else " ".join(command[1:4])

    def named(self, name: str) -> list[list[str]]:
        return [c for c in self.calls if self.kind(c) == name]

    def mutating_calls(self) -> list[list[str]]:
        return [c for c in self.calls if self.kind(c) in MUTATING]

    def traffic(self) -> dict[str, int]:
        return {e["revisionName"]: e["percent"] for e in self.service["status"]["traffic"]}

    def __call__(self, command: Sequence[str]) -> str:
        self.calls.append(list(command))
        kind = self.kind(command)
        if kind in self.fail:
            if kind == "run services update-traffic":
                self.shift_failed = True
                if self.shift_error_applies:
                    self._shift(command)
            raise GcloudError(self.fail[kind])
        if kind == "run services describe":
            if self.service is None:
                raise GcloudError("run services describe failed (exit 1): Cannot find service")
            if self.shift_failed and not self.traffic_readable_after_shift_fault:
                raise GcloudError("run services describe failed (exit 1): 503")
            return json.dumps(self.service)
        if kind == "run revisions describe":
            name = command[4]
            return json.dumps({"metadata": {"labels": self.revision_labels.get(name, {})}})
        if kind == "builds submit":
            return json.dumps(self.build_json)
        if kind == "run deploy":
            return self._deploy(command)
        if kind == "run services update-traffic":
            self._shift(command)
            return ""
        raise AssertionError(f"unexpected gcloud call: {command}")

    def _deploy(self, command: Sequence[str]) -> str:
        tag = next(a for a in command if a.startswith("--tag=")).split("=", 1)[1]
        labels = next(a for a in command if a.startswith("--update-labels=")).split("=", 1)[1]
        self.revision_labels[NEW_REVISION] = dict(p.split("=", 1) for p in labels.split(","))
        self.service["status"]["traffic"].append(
            {
                "revisionName": NEW_REVISION,
                "percent": 0,
                "tag": tag,
                "url": f"https://{tag}---agentwatch-web-wpszzd7ura-uc.a.run.app",
            }
        )
        return ""

    def _shift(self, command: Sequence[str]) -> None:
        target = next(a for a in command if a.startswith("--to-revisions="))
        name, percent = target.split("=", 1)[1].split("=")
        for entry in self.service["status"]["traffic"]:
            entry["percent"] = int(percent) if entry["revisionName"] == name else 0


class FakeWeb:
    """A recording `Fetch`: each host answers from a script, the last answer repeating."""

    def __init__(self, scripts: Mapping[str, Sequence[FetchResponse | BaseException]]) -> None:
        self.scripts = {key: list(value) for key, value in scripts.items()}
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: float) -> FetchResponse:
        assert timeout > 0, "every request must be bounded"
        self.calls.append(url)
        for key, script in self.scripts.items():
            if url == key:
                answer = script.pop(0) if len(script) > 1 else script[0]
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        raise AssertionError(f"unexpected request: {url}")


def healthy_web(base: str) -> dict:
    return {
        f"{base}/login": [HEALTHY_LOGIN],
        f"{base}/": [HEALTHY_ROOT],
        f"{base}/runs": [HEALTHY_GUARDED],
    }


def web_for(tagged: Mapping | None = None, service: Mapping | None = None) -> FakeWeb:
    return FakeWeb({**(tagged or healthy_web(TAGGED_URL)), **(service or healthy_web(SERVICE_URL))})


class Clock:
    def __init__(self) -> None:
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def deploy_run(
    gcloud: FakeGcloud,
    web: FakeWeb,
    *,
    commit: str = COMMIT,
    dry_run: bool = False,
    force: bool = False,
    env: Mapping[str, str] = ENV,
    clock: Callable[[float], None] | None = None,
):
    return driver.run(
        commit=commit,
        runner=gcloud,
        fetch=web,
        env=env,
        dry_run=dry_run,
        force=force,
        sleep=clock or Clock(),
    )


# ---- decide: skip, force ---------------------------------------------------------------------


def test_skips_when_the_requested_commit_is_already_serving():
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12, "deploy-run": "7"})
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "skipped"
    assert SHA12 in result.reason
    assert gcloud.mutating_calls() == []


def test_force_deploys_the_commit_that_is_already_serving():
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    result = deploy_run(gcloud, web_for(), force=True)
    assert result.outcome == "deployed"
    assert len(gcloud.named("builds submit")) == 1


def test_a_different_serving_commit_is_replaced():
    gcloud = FakeGcloud(previous_labels={"git-sha": OLD_SHA12})
    assert deploy_run(gcloud, web_for()).outcome == "deployed"


def test_a_revision_without_a_commit_label_is_replaced():
    gcloud = FakeGcloud(previous_labels={})
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "deployed"


def test_the_commit_label_is_read_from_the_revision_taking_traffic_not_the_newest():
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    gcloud.service["status"]["traffic"].append(
        {"revisionName": "agentwatch-web-00009-new", "percent": 0, "tag": "w-other", "url": "u"}
    )
    assert deploy_run(gcloud, web_for()).outcome == "skipped"
    assert gcloud.named("run revisions describe")[0][4] == PREVIOUS_REVISION


@pytest.mark.parametrize("commit", ["", "main", "0123", "g" * 40, "A" * 40, COMMIT + "0", "x; ls"])
def test_a_malformed_commit_fails_before_any_call(commit):
    gcloud = FakeGcloud()
    result = deploy_run(gcloud, web_for(), commit=commit)
    assert result.outcome == "failed"
    assert gcloud.calls == []


def test_a_missing_project_setting_fails_without_a_call():
    gcloud = FakeGcloud()
    result = deploy_run(gcloud, web_for(), env={"GCP_LOCATION": REGION})
    assert result.outcome == "failed"
    assert "GCP_PROJECT_ID" in result.reason
    assert gcloud.calls == []


def test_a_missing_service_is_never_created():
    gcloud = FakeGcloud()
    gcloud.service = None
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert "docs/cloud-run-deployment.md" in result.reason
    assert gcloud.mutating_calls() == []


# ---- build and deploy arguments --------------------------------------------------------------


def test_the_build_command_is_exact():
    gcloud = FakeGcloud()
    deploy_run(gcloud, web_for())
    assert gcloud.named("builds submit") == [
        [
            "gcloud",
            "builds",
            "submit",
            "--config=deploy/cloudbuild/web.yaml",
            f"--project={PROJECT}",
            f"--gcs-source-staging-dir=gs://{PROJECT}_cloudbuild/source",
            "--suppress-logs",
            f"--substitutions=_IMAGE={IMAGE_REPOSITORY},_GIT_SHA={SHA12}",
            "--format=json",
            ".",
        ]
    ]


def test_the_deploy_command_is_exact_and_deploys_the_built_digest_without_traffic():
    gcloud = FakeGcloud()
    deploy_run(gcloud, web_for())
    assert gcloud.named("run deploy") == [
        [
            "gcloud",
            "run",
            "deploy",
            SERVICE,
            f"--project={PROJECT}",
            f"--region={REGION}",
            f"--image={IMAGE_REPOSITORY}@{DIGEST}",
            "--no-traffic",
            f"--tag=w-{SHA12}",
            f"--update-labels=git-sha={SHA12},deploy-run=42",
        ]
    ]


def test_the_deploy_does_not_touch_env_secrets_scaling_or_the_service_account():
    gcloud = FakeGcloud()
    deploy_run(gcloud, web_for())
    flags = {a.split("=", 1)[0] for a in gcloud.named("run deploy")[0]}
    for kept in (
        "--set-env-vars",
        "--update-env-vars",
        "--remove-env-vars",
        "--set-secrets",
        "--update-secrets",
        "--service-account",
        "--min-instances",
        "--max-instances",
        "--cpu",
        "--memory",
        "--allow-unauthenticated",
        "--labels",
    ):
        assert kept not in flags


def test_the_deploy_run_label_falls_back_when_no_run_id_is_given():
    gcloud = FakeGcloud()
    env = {k: v for k, v in ENV.items() if k != "GITHUB_RUN_ID"}
    deploy_run(gcloud, web_for(), env=env)
    assert f"--update-labels=git-sha={SHA12},deploy-run=local" in gcloud.named("run deploy")[0]


def test_a_build_without_a_digest_deploys_the_commit_tag_and_says_so():
    build = {"id": "build-123", "status": "SUCCESS", "results": {"images": []}}
    gcloud = FakeGcloud(build_json=build)
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "deployed"
    assert f"--image={IMAGE_REPOSITORY}:{SHA12}" in gcloud.named("run deploy")[0]
    assert any("digest" in note for note in result.notes)


def test_the_recorded_result_names_the_digest_and_both_revisions():
    result = deploy_run(FakeGcloud(), web_for())
    assert result.digest == DIGEST
    assert result.revision == NEW_REVISION
    assert result.previous_revision == PREVIOUS_REVISION


@pytest.mark.parametrize(
    "build",
    [{"id": "", "status": "SUCCESS"}, {"status": "SUCCESS"}, {"id": "b", "status": "FAILURE"}, []],
)
def test_an_unusable_build_report_fails_before_any_deploy(build):
    gcloud = FakeGcloud(build_json=build)
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert gcloud.named("run deploy") == []


def test_a_failed_build_fails_the_run_without_deploying():
    gcloud = FakeGcloud(fail={"builds submit": "builds submit failed (exit 1): build error"})
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert gcloud.named("run deploy") == []
    assert gcloud.named("run services update-traffic") == []


def test_a_failed_deploy_leaves_traffic_untouched():
    gcloud = FakeGcloud(fail={"run deploy": "run deploy failed (exit 1): quota"})
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert gcloud.named("run services update-traffic") == []


# ---- the pre-traffic check -------------------------------------------------------------------


def test_a_failed_precheck_leaves_traffic_untouched_and_exits_1(tmp_path):
    gcloud = FakeGcloud()
    web = web_for(tagged={f"{TAGGED_URL}/login": [UNHEALTHY], f"{TAGGED_URL}/": [UNHEALTHY]})
    code = driver.main(
        ["--commit", COMMIT, "--output-dir", str(tmp_path)],
        ENV,
        runner=gcloud,
        fetch=web,
        sleep=Clock(),
    )
    assert code == 1
    assert gcloud.named("run services update-traffic") == []
    assert gcloud.traffic()[PREVIOUS_REVISION] == 100
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["outcome"] == "failed"
    assert "traffic was not moved" in result["reason"]
    assert not any(url.startswith(SERVICE_URL) for url in web.calls)  # the service was not probed


def test_traffic_shifts_by_revision_name_never_latest():
    gcloud = FakeGcloud()
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "deployed"
    assert gcloud.named("run services update-traffic") == [
        [
            "gcloud",
            "run",
            "services",
            "update-traffic",
            SERVICE,
            f"--project={PROJECT}",
            f"--region={REGION}",
            f"--to-revisions={NEW_REVISION}=100",
        ]
    ]
    assert gcloud.traffic()[NEW_REVISION] == 100
    assert not any(
        "latest" in arg.lower() for arg in gcloud.named("run services update-traffic")[0]
    )


def test_the_tagged_revision_is_probed_before_traffic_moves_then_the_service():
    gcloud = FakeGcloud()
    web = web_for()
    deploy_run(gcloud, web)
    assert web.calls == [
        f"{TAGGED_URL}/login",
        f"{TAGGED_URL}/",
        f"{TAGGED_URL}/runs",
        f"{SERVICE_URL}/login",
        f"{SERVICE_URL}/",
        f"{SERVICE_URL}/runs",
    ]


def test_the_precheck_retries_a_revision_that_is_still_starting_then_succeeds():
    gcloud = FakeGcloud()
    clock = Clock()
    starting = {
        f"{TAGGED_URL}/login": [UNHEALTHY, UNHEALTHY, HEALTHY_LOGIN],
        f"{TAGGED_URL}/": [HEALTHY_ROOT],
        f"{TAGGED_URL}/runs": [HEALTHY_GUARDED],
    }
    result = deploy_run(gcloud, web_for(tagged=starting), clock=clock)
    assert result.outcome == "deployed"
    assert clock.sleeps == [10.0, 10.0]
    assert any("attempt 3" in note for note in result.notes)


def test_the_precheck_gives_up_after_six_attempts():
    gcloud = FakeGcloud()
    clock = Clock()
    down = {
        f"{TAGGED_URL}/login": [UNHEALTHY],
        f"{TAGGED_URL}/": [UNHEALTHY],
        f"{TAGGED_URL}/runs": [UNHEALTHY],
    }
    result = deploy_run(gcloud, web_for(tagged=down), clock=clock)
    assert result.outcome == "failed"
    assert clock.sleeps == [10.0] * 5
    assert "6 attempts" in result.reason
    assert gcloud.named("run services update-traffic") == []


def test_a_transport_error_is_a_problem_not_a_crash():
    gcloud = FakeGcloud()
    down = {
        f"{TAGGED_URL}/login": [TimeoutError(f"secret {SECRET}")],
        f"{TAGGED_URL}/": [HEALTHY_ROOT],
        f"{TAGGED_URL}/runs": [HEALTHY_GUARDED],
    }
    result = deploy_run(gcloud, web_for(tagged=down))
    assert result.outcome == "failed"
    assert "TimeoutError" in result.reason
    assert SECRET not in result.reason


# ---- the checks themselves -------------------------------------------------------------------


def check(
    login: FetchResponse,
    root: FetchResponse,
    mode="required",
    guarded: FetchResponse = HEALTHY_GUARDED,
) -> list[str]:
    web = FakeWeb(
        {
            f"{SERVICE_URL}/login": [login],
            f"{SERVICE_URL}/": [root],
            f"{SERVICE_URL}/runs": [guarded],
        }
    )
    return probe.check_web(web, SERVICE_URL, mode)


def test_a_healthy_revision_passes():
    assert check(HEALTHY_LOGIN, HEALTHY_ROOT) == []


def test_a_200_with_the_wrong_body_fails_the_check():
    problems = check(FetchResponse(200, None, "<html>Welcome to nginx</html>"), HEALTHY_ROOT)
    assert len(problems) == 1
    assert "does not contain AgentWatch" in problems[0]
    assert "nginx" not in problems[0]


def test_a_non_200_login_fails_the_check():
    assert any("HTTP 500" in p for p in check(FetchResponse(500, None, "AgentWatch"), HEALTHY_ROOT))


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.test/login",
        "//evil.example.test/login",
        "https://agentwatch-web-other-uc.a.run.app/login",
        "http://agentwatch-web-wpszzd7ura-uc.a.run.app/login",
        "/runs",
        "/login/extra",
        "/\\evil.example.test",
        "",
        None,
    ],
)
def test_a_redirect_to_another_place_fails_the_check(location):
    problems = check(HEALTHY_LOGIN, HEALTHY_ROOT, guarded=FetchResponse(307, location, ""))
    assert len(problems) == 1
    assert "somewhere other than /login" in problems[0]


@pytest.mark.parametrize(
    "location",
    [
        "/login",
        "/login?next=%2Fruns",
        f"{SERVICE_URL}/login",
        f"{SERVICE_URL}/login?next=%2Fruns",
    ],
)
def test_a_redirect_to_login_on_the_same_host_passes(location):
    assert check(HEALTHY_LOGIN, HEALTHY_ROOT, guarded=FetchResponse(307, location, "")) == []


@pytest.mark.parametrize("status", [200, 301, 302, 308, 401, 500])
def test_a_guarded_page_must_answer_307_when_sign_in_is_required(status):
    problems = check(
        HEALTHY_LOGIN, HEALTHY_ROOT, guarded=FetchResponse(status, "/login", "")
    )
    assert problems and "expected 307" in problems[0]


@pytest.mark.parametrize("status", [301, 307, 404, 500])
def test_the_root_must_answer_200_when_sign_in_is_required(status):
    problems = check(HEALTHY_LOGIN, FetchResponse(status, "/login", ""))
    assert problems and "expected 200" in problems[0]


def test_a_200_root_that_is_not_the_landing_page_fails_when_sign_in_is_required():
    problems = check(HEALTHY_LOGIN, FetchResponse(200, None, "<html>AgentWatch home</html>"))
    assert len(problems) == 1
    assert "not the landing page" in problems[0]


def test_when_sign_in_is_off_the_root_must_answer_200():
    assert check(HEALTHY_LOGIN, FetchResponse(200, None, "<html></html>"), mode="off") == []
    assert check(HEALTHY_LOGIN, FetchResponse(307, "/login", ""), mode="off") != []


@pytest.mark.parametrize(
    "url",
    [
        "http://w.agentwatch-web-x-uc.a.run.app",
        "https://example.test",
        "https://evil.run.app.example.test",
        "file:///etc/passwd",
        "",
    ],
)
def test_only_an_https_cloud_run_address_is_probed(url):
    web = FakeWeb({})
    problems = probe.check_web(web, url, "required")
    assert problems == ["the revision URL is not an https Cloud Run address, so it was not probed"]
    assert web.calls == []


def test_a_bad_url_is_not_retried():
    clock = Clock()
    problems, attempts = probe.check_with_retries(
        FakeWeb({}), "https://example.test", "required", clock
    )
    assert problems and attempts == 1
    assert clock.sleeps == []


def test_a_service_url_from_gcloud_that_is_not_cloud_run_fails_the_deploy():
    gcloud = FakeGcloud()
    original = gcloud._deploy

    def deploy_with_odd_url(command):
        original(command)
        gcloud.service["status"]["traffic"][-1]["url"] = "https://example.test"
        return ""

    gcloud._deploy = deploy_with_odd_url
    web = FakeWeb({})
    result = deploy_run(gcloud, web)
    assert result.outcome == "failed"
    assert web.calls == []
    assert gcloud.named("run services update-traffic") == []


# ---- the expected sign-in mode ---------------------------------------------------------------


def test_the_expected_mode_defaults_to_required_when_the_service_sets_none():
    gcloud = FakeGcloud()
    web = web_for()
    deploy_run(gcloud, web)
    assert f"{TAGGED_URL}/" in web.calls
    # the redirect passed, so the check expected one


@pytest.mark.parametrize("value", ["", "required", " required "])
def test_required_and_empty_values_expect_the_redirect(value):
    gcloud = FakeGcloud(service=service_description(auth=value))
    assert deploy_run(gcloud, web_for()).outcome == "deployed"


def test_a_service_with_sign_in_off_expects_200_at_the_root_and_warns():
    gcloud = FakeGcloud(service=service_description(auth="off"))
    ok_root = FetchResponse(200, None, "<html></html>")
    web = web_for(
        tagged={f"{TAGGED_URL}/login": [HEALTHY_LOGIN], f"{TAGGED_URL}/": [ok_root]},
        service={f"{SERVICE_URL}/login": [HEALTHY_LOGIN], f"{SERVICE_URL}/": [ok_root]},
    )
    result = deploy_run(gcloud, web)
    assert result.outcome == "deployed"
    assert any("AGENTWATCH_WEB_AUTH=off" in note for note in result.notes)


@pytest.mark.parametrize("value", ["OFF", "disabled", "true"])
def test_an_invalid_sign_in_setting_fails_before_the_build(value):
    gcloud = FakeGcloud(service=service_description(auth=value))
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert "AGENTWATCH_WEB_AUTH" in result.reason
    assert gcloud.mutating_calls() == []


# ---- after the shift: re-check and rollback --------------------------------------------------


def broken_after_shift() -> FakeWeb:
    return web_for(service={f"{SERVICE_URL}/login": [UNHEALTHY], f"{SERVICE_URL}/": [UNHEALTHY]})


def test_a_failed_recheck_rolls_back_to_the_previous_revision_by_name(tmp_path):
    gcloud = FakeGcloud()
    code = driver.main(
        ["--commit", COMMIT, "--output-dir", str(tmp_path)],
        ENV,
        runner=gcloud,
        fetch=broken_after_shift(),
        sleep=Clock(),
    )
    assert code == 1
    shifts = gcloud.named("run services update-traffic")
    assert [s[-1] for s in shifts] == [
        f"--to-revisions={NEW_REVISION}=100",
        f"--to-revisions={PREVIOUS_REVISION}=100",
    ]
    assert gcloud.traffic()[PREVIOUS_REVISION] == 100
    assert gcloud.traffic()[NEW_REVISION] == 0
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["outcome"] == "rolled_back"
    assert PREVIOUS_REVISION in result["reason"]


def test_a_healthy_recheck_does_not_roll_back():
    gcloud = FakeGcloud()
    assert deploy_run(gcloud, web_for()).outcome == "deployed"
    assert len(gcloud.named("run services update-traffic")) == 1
    assert gcloud.traffic()[NEW_REVISION] == 100


def test_a_failed_rollback_is_reported_as_failed_with_the_cause():
    class Rollback(FakeGcloud):
        def __call__(self, command):
            if (
                self.kind(command) == "run services update-traffic"
                and f"{PREVIOUS_REVISION}=" in command[-1]
            ):
                self.calls.append(list(command))
                raise GcloudError("run services update-traffic failed (exit 1): denied")
            return super().__call__(command)

    result = deploy_run(Rollback(), broken_after_shift())
    assert result.outcome == "failed"
    assert "rolling back" in result.reason and "also failed" in result.reason


def test_a_failed_recheck_without_a_previous_revision_cannot_roll_back():
    gcloud = FakeGcloud(service=service_description(serving=None))
    result = deploy_run(gcloud, broken_after_shift())
    assert result.outcome == "failed"
    assert "no previous revision" in result.reason


def test_a_failed_shift_that_left_traffic_alone_says_so():
    gcloud = FakeGcloud(
        fail={"run services update-traffic": "run services update-traffic failed (exit 1): boom"}
    )
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert "traffic is still where it was" in result.reason


def test_a_shift_error_that_did_apply_goes_on_to_the_recheck():
    gcloud = FakeGcloud(
        fail={
            "run services update-traffic": "run services update-traffic failed (exit 1): timeout"
        },
        shift_error_applies=True,
    )
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "deployed"
    assert any("reported an error" in note for note in result.notes)


def test_a_shift_error_with_unreadable_traffic_is_reported_as_unknown():
    gcloud = FakeGcloud(
        fail={
            "run services update-traffic": "run services update-traffic failed (exit 1): timeout"
        },
        traffic_readable_after_shift_fault=False,
    )
    result = deploy_run(gcloud, web_for())
    assert result.outcome == "failed"
    assert "traffic state unknown" in result.reason


# ---- dry run ---------------------------------------------------------------------------------


def test_a_dry_run_makes_no_write_call_and_probes_nothing(tmp_path):
    gcloud = FakeGcloud(previous_labels={"git-sha": OLD_SHA12})
    web = FakeWeb({})
    code = driver.main(
        ["--commit", COMMIT, "--output-dir", str(tmp_path), "--dry-run"],
        ENV,
        runner=gcloud,
        fetch=web,
        sleep=Clock(),
    )
    assert code == 0
    assert gcloud.mutating_calls() == []
    assert web.calls == []
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["outcome"] == "skipped"
    assert "dry run" in result["reason"] and SHA12 in result["reason"]


def test_a_dry_run_reports_the_skip_decision_when_the_commit_is_serving():
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    result = deploy_run(gcloud, FakeWeb({}), dry_run=True)
    assert result.outcome == "skipped"
    assert gcloud.mutating_calls() == []


def test_a_dry_run_with_force_names_what_it_would_do():
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    result = deploy_run(gcloud, FakeWeb({}), dry_run=True, force=True)
    assert "would deploy" in result.reason
    assert gcloud.mutating_calls() == []


def test_a_dry_run_still_rejects_an_invalid_sign_in_setting():
    gcloud = FakeGcloud(service=service_description(auth="bogus"))
    assert deploy_run(gcloud, FakeWeb({}), dry_run=True).outcome == "failed"


# ---- outputs and secrets ---------------------------------------------------------------------


def run_main(tmp_path, gcloud, web, capsys, extra=()):
    code = driver.main(
        ["--commit", COMMIT, "--output-dir", str(tmp_path), *extra],
        {**ENV, "SOME_TOKEN": SECRET},
        runner=gcloud,
        fetch=web,
        sleep=Clock(),
    )
    out = capsys.readouterr()
    written = "".join(p.read_text() for p in sorted(tmp_path.iterdir()))
    return code, out.out + out.err, written


def test_the_three_output_files_have_the_documented_shape(tmp_path, capsys):
    code, _, _ = run_main(tmp_path, FakeGcloud(), web_for(), capsys)
    assert code == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["result.json", "slack.json", "summary.md"]
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["outcome"] == "deployed"
    assert result["service"] == SERVICE
    assert result["commit"] == COMMIT
    summary = (tmp_path / "summary.md").read_text()
    assert summary.startswith("## Web deploy")
    assert SHA12 in summary and RUN_URL in summary
    slack = json.loads((tmp_path / "slack.json").read_text())
    assert list(slack) == ["text"]
    assert SHA12 in slack["text"] and "deployed" in slack["text"] and RUN_URL in slack["text"]


def test_a_credential_in_gcloud_error_text_never_reaches_a_file_or_stdout(tmp_path, capsys):
    leak = (
        f"run deploy failed (exit 1): Authorization: Bearer {SECRET} token={SECRET} "
        f"password=hunter2hunter2 {SECRET}"
    )
    gcloud = FakeGcloud(fail={"run deploy": leak})
    code, shown, written = run_main(tmp_path, gcloud, web_for(), capsys)
    assert code == 1
    for text in (shown, written):
        assert SECRET not in text
        assert "hunter2hunter2" not in text
        assert "Bearer " + SECRET not in text
    assert "[redacted]" in written


def test_response_bodies_and_env_values_never_reach_the_outputs(tmp_path, capsys):
    secret_body = FetchResponse(500, f"secret {SECRET}", f"stack trace with {SECRET}")
    web = web_for(tagged={f"{TAGGED_URL}/login": [secret_body], f"{TAGGED_URL}/": [secret_body]})
    gcloud = FakeGcloud(service=service_description())
    gcloud.service["spec"]["template"]["spec"]["containers"][0]["env"].append(
        {"name": "AGENTWATCH_INSIGHTS_API_KEY", "value": SECRET}
    )
    code, shown, written = run_main(tmp_path, gcloud, web, capsys)
    assert code == 1
    assert SECRET not in shown + written
    assert "AGENTWATCH_INSIGHTS_API_KEY" not in shown + written


def test_slack_text_for_a_failure_names_the_commit_outcome_and_run(tmp_path, capsys):
    gcloud = FakeGcloud()
    run_main(tmp_path, gcloud, broken_after_shift(), capsys)
    text = json.loads((tmp_path / "slack.json").read_text())["text"]
    assert SHA12 in text and "rolled_back" in text and RUN_URL in text


def test_the_exit_code_is_zero_for_a_skip_and_one_for_a_failure(tmp_path, capsys):
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    code, _, _ = run_main(tmp_path, gcloud, FakeWeb({}), capsys)
    assert code == 0
    bad = FakeGcloud(fail={"builds submit": "builds submit failed (exit 1): x"})
    code, _, _ = run_main(tmp_path / "bad", bad, FakeWeb({}), capsys)
    assert code == 1


def test_force_is_a_command_line_flag(tmp_path, capsys):
    gcloud = FakeGcloud(previous_labels={"git-sha": SHA12})
    code, _, _ = run_main(tmp_path, gcloud, web_for(), capsys, extra=["--force"])
    assert code == 0
    assert len(gcloud.named("run deploy")) == 1


def test_an_unexpected_exception_is_not_swallowed_as_a_result():
    class Boom(FakeGcloud):
        def __call__(self, command):
            raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        deploy_run(Boom(), web_for())


# ---- the real runner and fetch ---------------------------------------------------------------


def test_the_runner_runs_without_a_shell_and_bounds_every_command(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"], seen["kwargs"] = command, kwargs
        return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setattr(driver.subprocess, "run", fake_run)
    assert driver.gcloud_runner(["gcloud", "run", "services", "describe"]) == "ok"
    assert seen["kwargs"]["timeout"] == driver.COMMAND_TIMEOUT_SECONDS
    assert not seen["kwargs"].get("shell")
    driver.gcloud_runner(["gcloud", "builds", "submit"])
    assert seen["kwargs"]["timeout"] == driver.BUILD_TIMEOUT_SECONDS


def test_the_runner_turns_a_timeout_a_failure_and_a_missing_binary_into_gcloud_errors(monkeypatch):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(driver.subprocess, "run", timeout)
    with pytest.raises(GcloudError, match="timed out"):
        driver.gcloud_runner(["gcloud", "run", "deploy"])

    def failing(command, **kwargs):
        return subprocess.CompletedProcess(command, 2, stdout="", stderr="x" * 2000 + "tail")

    monkeypatch.setattr(driver.subprocess, "run", failing)
    with pytest.raises(GcloudError, match="exit 2") as caught:
        driver.gcloud_runner(["gcloud", "run", "deploy"])
    assert len(str(caught.value)) < 700 and str(caught.value).endswith("tail")

    def missing(command, **kwargs):
        raise FileNotFoundError("no gcloud")

    monkeypatch.setattr(driver.subprocess, "run", missing)
    with pytest.raises(GcloudError, match="could not start"):
        driver.gcloud_runner(["gcloud", "run", "deploy"])


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/redirect":
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.end_headers()
        elif self.path == "/big":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"a" * (probe.MAX_BODY_BYTES + 5000))
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"AgentWatch")

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_the_default_fetch_does_not_follow_a_redirect(local_server):
    response = probe.default_fetch(local_server + "/redirect", 5.0)
    assert response.status == 307
    assert response.location == "http://127.0.0.1:1/elsewhere"


def test_the_default_fetch_bounds_the_body_it_reads(local_server):
    assert len(probe.default_fetch(local_server + "/big", 5.0).body) == probe.MAX_BODY_BYTES
    assert probe.default_fetch(local_server + "/", 5.0).body == "AgentWatch"


def test_the_default_fetch_sends_no_credentials():
    request_headers = {}

    class Recording(Handler):
        def do_GET(self):
            request_headers.update({k.lower(): v for k, v in self.headers.items()})
            super().do_GET()

    server = HTTPServer(("127.0.0.1", 0), Recording)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        probe.default_fetch(f"http://127.0.0.1:{server.server_port}/", 5.0)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert "authorization" not in request_headers
    assert "cookie" not in request_headers
