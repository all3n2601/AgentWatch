"""The driver must pass exactly the substitutions `deploy/cloudbuild/web.yaml` declares, the
Docker context must exclude the credentials file that `google-github-actions/auth` writes, and
the workflow must trigger on every path the web image is built from."""

import fnmatch
import re
from pathlib import Path

import pytest
from test_web_run import SHA12, FakeGcloud, FakeWeb, deploy_run

REPOSITORY = Path(__file__).resolve().parents[3]
WEB_CONFIG = REPOSITORY / "deploy" / "cloudbuild" / "web.yaml"
WEB_DOCKERFILE = REPOSITORY / "deploy" / "docker" / "web.Dockerfile"
WEB_DOCKERIGNORE = REPOSITORY / "deploy" / "docker" / "web.Dockerfile.dockerignore"
WORKFLOW = REPOSITORY / ".github" / "workflows" / "deploy-web.yaml"
# `google-github-actions/auth` writes `gha-creds-<random>.json` into the workspace;
# `gcloud builds submit .` uploads the workspace, so the Docker context must not carry it either.
CREDENTIALS_PATTERN = "gha-creds-*.json"


def web_substitutions() -> tuple[set[str], set[str]]:
    """The keys web.yaml declares under `substitutions:` and every `$_NAME` it uses."""
    text = WEB_CONFIG.read_text(encoding="utf-8")
    block = re.search(r"^substitutions:\n((?:[ \t]+.*\n|[ \t]*\n)+)", text, re.MULTILINE)
    assert block, "web.yaml has no substitutions block"
    declared = set(re.findall(r"^[ \t]+(_[A-Z0-9_]+):", block.group(1), re.MULTILINE))
    body = "\n".join(
        line for line in text.replace(block.group(0), "").splitlines() if not line.startswith("#")
    )
    return declared, set(re.findall(r"\$\{?(_[A-Z0-9_]+)", body))


def test_web_yaml_uses_every_substitution_it_declares():
    declared, used = web_substitutions()
    assert declared == used == {"_IMAGE", "_GIT_SHA"}


def test_the_driver_passes_exactly_the_substitutions_web_yaml_declares():
    gcloud = FakeGcloud()
    deploy_run(gcloud, FakeWeb({}), dry_run=False)
    argument = next(a for a in gcloud.named("builds submit")[0] if a.startswith("--substitutions="))
    passed = {pair.split("=", 1)[0] for pair in argument.split("=", 1)[1].split(",")}
    assert passed == web_substitutions()[0]
    assert f"_GIT_SHA={SHA12}" in argument


def test_the_credentials_file_is_excluded_from_the_web_docker_context():
    lines = WEB_DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
    assert CREDENTIALS_PATTERN in [line.strip() for line in lines]


def test_web_yaml_builds_the_dockerfile_the_workflow_triggers_on():
    assert "deploy/docker/web.Dockerfile" in WEB_CONFIG.read_text(encoding="utf-8")


def copied_sources() -> set[str]:
    """The repository paths web.Dockerfile copies into the image (its COPY sources)."""
    sources: set[str] = set()
    for line in WEB_DOCKERFILE.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and parts[0] == "COPY":
            sources.update(part for part in parts[1:-1] if not part.startswith("--"))
    return sources


def workflow_trigger_paths() -> list[str]:
    text = WORKFLOW.read_text(encoding="utf-8")
    block = re.search(r"^    paths:\n((?:      - .*\n)+)", text, re.MULTILINE)
    assert block, "deploy-web.yaml has no push paths"
    return re.findall(r'- "([^"]+)"', block.group(1))


def covers(trigger: str, source: str) -> bool:
    """Whether a push touching `source` (a file or a directory) matches the trigger glob."""
    if not trigger.endswith("**"):
        return fnmatch.fnmatchcase(source, trigger)
    prefix = trigger.removesuffix("**")
    return source.startswith(prefix) or prefix.startswith(source.rstrip("/") + "/")


@pytest.mark.parametrize("source", sorted(copied_sources()))
def test_every_path_the_web_image_copies_triggers_the_workflow(source):
    assert any(covers(trigger, source) for trigger in workflow_trigger_paths()), source


def test_the_workflow_triggers_on_its_own_driver_and_files():
    triggers = workflow_trigger_paths()
    for own in (
        ".github/workflows/deploy-web.yaml",
        "deploy/web-deploy/run.py",
        "deploy/cloudbuild/web.yaml",
        "deploy/docker/web.Dockerfile",
        "deploy/docker/web.Dockerfile.dockerignore",
    ):
        assert any(covers(trigger, own) for trigger in triggers), own
