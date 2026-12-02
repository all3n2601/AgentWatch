"""The SDK wheel is built reproducibly, described by an honest manifest and installs on its own."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from email.parser import Parser
from pathlib import Path

import pytest
from agentwatch_sdk import __version__

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "build_sdk_wheel.py"
SDK_PYPROJECT = REPO / "packages" / "sdk-python" / "pyproject.toml"
FIXED_EPOCH = "1767312000"  # 2026-01-02T00:00:00Z, fixed so two builds see the same clock
MANIFEST_KEYS = {
    "filename",
    "version",
    "sha256",
    "size_bytes",
    "requires_python",
    "built_from_commit",
}
WHEEL_FILENAME = re.compile(r"^agentwatch_sdk-[0-9A-Za-z.+!_-]+-py3-none-any\.whl$")
BUILD_TIMEOUT_SECONDS = 300
INSTALL_TIMEOUT_SECONDS = 300
FORBIDDEN_MEMBER_PARTS = ("tests/", "examples/", "__pycache__", ".pyc", ".env", "secret")

UV = shutil.which("uv")


def build(output: Path, *, epoch: str | None = FIXED_EPOCH, path: str | None = None):
    environment = os.environ.copy()
    if epoch is None:
        environment.pop("SOURCE_DATE_EPOCH", None)
    else:
        environment["SOURCE_DATE_EPOCH"] = epoch
    if path is not None:
        environment["PATH"] = path
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_SECONDS,
        env=environment,
        check=False,
    )


def built(output: Path) -> tuple[Path, dict]:
    result = build(output)
    assert result.returncode == 0, result.stderr
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    return output / manifest["filename"], manifest


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wheel_metadata(wheel: Path):
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        return Parser().parsestr(archive.read(name).decode("utf-8"))


@pytest.fixture(scope="module")
def built_once(tmp_path_factory) -> tuple[Path, dict]:
    return built(tmp_path_factory.mktemp("sdk-wheel") / "out")


def test_uv_is_available_for_the_build():
    # A missing tool must fail the suite rather than silently skip every wheel check.
    assert UV is not None, "uv is required to build and install the SDK wheel"


def test_wheel_build_is_reproducible(tmp_path):
    first_wheel, first = built(tmp_path / "first")
    second_wheel, second = built(tmp_path / "second")

    assert first_wheel.name == second_wheel.name
    assert sha256(first_wheel) == sha256(second_wheel)
    assert first["sha256"] == second["sha256"]


def test_a_different_source_date_epoch_changes_the_wheel(tmp_path):
    # Guards the reproducibility test above against passing only because the clock is ignored.
    first_wheel, _ = built(tmp_path / "first")
    result = build(tmp_path / "second", epoch=str(int(FIXED_EPOCH) + 86400 * 3650))
    assert result.returncode == 0, result.stderr
    second_wheel = tmp_path / "second" / first_wheel.name
    assert sha256(first_wheel) != sha256(second_wheel)


def test_manifest_matches_wheel(built_once):
    wheel, manifest = built_once
    metadata = wheel_metadata(wheel)

    assert set(manifest) == MANIFEST_KEYS
    assert WHEEL_FILENAME.fullmatch(manifest["filename"])
    assert manifest["filename"] == wheel.name
    assert manifest["sha256"] == sha256(wheel)
    assert manifest["size_bytes"] == wheel.stat().st_size
    assert manifest["version"] == metadata["Version"]
    assert manifest["requires_python"] == metadata["Requires-Python"]
    assert re.fullmatch(r"[0-9a-f]{64}", manifest["sha256"])
    assert re.fullmatch(r"[0-9a-f]{40}(-dirty)?", manifest["built_from_commit"])


def test_build_replaces_the_previous_wheel_without_leaving_scratch_files(tmp_path):
    output = tmp_path / "out"
    stale = output / "agentwatch_sdk-0.0.1-py3-none-any.whl"
    output.mkdir()
    stale.write_bytes(b"an older release")

    wheel, _ = built(output)

    assert sorted(path.name for path in output.iterdir()) == sorted(["manifest.json", wheel.name])
    assert not [path for path in tmp_path.iterdir() if path.name != "out"]


def test_version_has_one_source(built_once):
    wheel, manifest = built_once
    project = tomllib.loads(SDK_PYPROJECT.read_text(encoding="utf-8"))["project"]

    # The version is declared once, in agentwatch_sdk/__init__.py, and read by the build.
    assert "version" not in project
    assert "version" in project["dynamic"]
    assert wheel_metadata(wheel)["Version"] == __version__
    assert manifest["version"] == __version__


def test_wheel_contains_only_the_sdk_package(built_once):
    wheel, _ = built_once
    with zipfile.ZipFile(wheel) as archive:
        members = archive.namelist()

    for member in members:
        assert member.startswith(("agentwatch_sdk/", "agentwatch_sdk-")), member
        lowered = member.lower()
        if member.startswith("agentwatch_sdk/"):
            assert not any(part in lowered for part in FORBIDDEN_MEMBER_PARTS), member
    assert "agentwatch_sdk/__init__.py" in members
    assert "agentwatch_sdk/client.py" in members
    assert any(member.endswith(".dist-info/METADATA") for member in members)


def test_missing_uv_fails_with_a_clear_message(tmp_path):
    empty_path = tmp_path / "no-tools"
    empty_path.mkdir()
    result = build(tmp_path / "out", path=str(empty_path))

    assert result.returncode != 0
    assert "uv" in result.stderr
    assert not (tmp_path / "out" / "manifest.json").exists()


def test_without_a_clock_or_git_checkout_the_build_refuses(tmp_path):
    # SOURCE_DATE_EPOCH unset and not a git work tree: a wheel stamped with "now" is not
    # reproducible, so the script must stop instead of choosing a clock.
    copied = tmp_path / "repo"
    (copied / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, copied / "scripts" / SCRIPT.name)
    environment = os.environ.copy()
    environment.pop("SOURCE_DATE_EPOCH", None)
    result = subprocess.run(
        [sys.executable, str(copied / "scripts" / SCRIPT.name), "--output", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_SECONDS,
        env=environment,
        check=False,
    )

    assert result.returncode != 0
    assert "SOURCE_DATE_EPOCH" in result.stderr
    assert not (tmp_path / "out").exists()


def test_wheel_installs_and_imports_in_a_clean_venv(built_once, tmp_path):
    assert UV is not None
    wheel, manifest = built_once
    venv = tmp_path / "venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [UV, "venv", "--python", sys.executable, str(venv)],
        capture_output=True,
        text=True,
        timeout=INSTALL_TIMEOUT_SECONDS,
        check=True,
    )
    # --offline resolves the wheel's own dependencies (pydantic) from the local uv cache, so the
    # test installs the real dependency set and never reaches the network.
    install = subprocess.run(
        [UV, "pip", "install", "--offline", "--python", str(python), str(wheel)],
        capture_output=True,
        text=True,
        timeout=INSTALL_TIMEOUT_SECONDS,
        check=False,
    )
    assert install.returncode == 0, install.stderr

    probe = (
        "import json, agentwatch_sdk;"
        "print(json.dumps([agentwatch_sdk.__version__,"
        " hasattr(agentwatch_sdk, 'LiveClient'), hasattr(agentwatch_sdk, 'RunCreate'),"
        " agentwatch_sdk.__file__]))"
    )
    # -I and a directory outside the repository keep the repo's source tree off sys.path, so the
    # import can only resolve to the installed wheel.
    result = subprocess.run(
        [str(python), "-I", "-c", probe],
        capture_output=True,
        text=True,
        timeout=INSTALL_TIMEOUT_SECONDS,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    version, has_client, has_run_create, location = json.loads(result.stdout)
    assert version == manifest["version"]
    assert has_client and has_run_create
    assert str(venv) in location
