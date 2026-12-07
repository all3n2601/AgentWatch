"""The Cloud Build context must never carry the Google Cloud credentials file that
`google-github-actions/auth` writes into the workspace, and the driver must pass exactly the
substitutions that `deploy/cloudbuild/worker.yaml` declares."""

import importlib.util
import json
import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[3]
# `google-github-actions/auth` (create_credentials_file, on by default) writes `gha-creds-<random>.json`
# into the workspace; `gcloud builds submit .` would upload it and `COPY . .` would bake it in.
CREDENTIALS_PATTERN = "gha-creds-*.json"
WORKER_CONFIG = REPOSITORY / "deploy" / "cloudbuild" / "worker.yaml"


def entries(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def test_the_credentials_file_is_ignored_by_git_and_so_by_gcloud_uploads() -> None:
    # gcloud builds its upload ignore list from .gitignore when there is no .gcloudignore.
    assert not (REPOSITORY / ".gcloudignore").exists()
    assert CREDENTIALS_PATTERN in entries(REPOSITORY / ".gitignore")


def test_the_credentials_file_is_excluded_from_the_worker_docker_context() -> None:
    dockerignore = REPOSITORY / "deploy" / "docker" / "worker.Dockerfile.dockerignore"
    assert CREDENTIALS_PATTERN in entries(dockerignore)


def load_driver():
    spec = importlib.util.spec_from_file_location(
        "run_driver_drift", Path(__file__).resolve().parents[1] / "run.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def worker_substitutions() -> tuple[set[str], set[str]]:
    """The keys worker.yaml declares under `substitutions:` and every `$_NAME` it uses."""
    text = WORKER_CONFIG.read_text(encoding="utf-8")
    block = re.search(r"^substitutions:\n((?:[ \t]+.*\n|[ \t]*\n)+)", text, re.MULTILINE)
    assert block, "worker.yaml has no substitutions block"
    declared = set(re.findall(r"^[ \t]+(_[A-Z0-9_]+):", block.group(1), re.MULTILINE))
    body = text.replace(block.group(0), "")
    used = set(re.findall(r"\$\{?(_[A-Z0-9_]+)", body))
    return declared, used


def test_worker_yaml_uses_every_substitution_it_declares() -> None:
    declared, used = worker_substitutions()
    assert declared == used


def test_the_driver_passes_exactly_the_substitutions_worker_yaml_declares() -> None:
    declared, _ = worker_substitutions()
    commands: list[list[str]] = []

    def runner(command):
        commands.append(list(command))
        return "build-1\n"

    driver = load_driver()
    driver.build_image(
        driver.Gcp(runner, "agentwatch-test", "us-central1"),
        "candidate",
        "m-aaaaaaaaaaaa",
        "0" * 64,
    )
    flag = next(arg for arg in commands[0] if arg.startswith("--substitutions="))
    passed = {pair.split("=", 1)[0] for pair in flag.removeprefix("--substitutions=").split(",")}
    assert passed == declared, json.dumps(sorted(passed ^ declared))
