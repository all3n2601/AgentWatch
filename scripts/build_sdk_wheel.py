"""Build the AgentWatch Python SDK wheel and its integrity manifest.

Writes `<output>/agentwatch_sdk-<version>-py3-none-any.whl` and `<output>/manifest.json`
(`filename`, `version`, `sha256`, `size_bytes`, `requires_python`, `built_from_commit`). The web
app (Settings > SDK and `GET /api/sdk/wheel`) serves that directory (AGENTWATCH_SDK_DIR) and
checks the wheel's size and SHA-256 against the manifest on every download; it refuses a
mismatch rather than serve it. The checksum guards against a damaged or stale file, not against
someone who can write both files.

The build is reproducible given the same toolchain: SOURCE_DATE_EPOCH fixes every timestamp
inside the wheel. It defaults to the commit time of HEAD (`git log -1 --format=%ct`); set it to
override. The same commit, the same SOURCE_DATE_EPOCH, the same uv and the pinned hatchling (the
SDK's `[build-system] requires`) give the same SHA-256. The manifest records the commit, not the
toolchain, so the script prints the uv and hatchling versions it used. The wheel is built in a
scratch directory beside the output and moved into place, the manifest last, so a half-written
wheel is never served.

Only the standard library is used so the script runs before any project environment exists.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from email.parser import Parser
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SDK_PACKAGE = "agentwatch-sdk"
DEFAULT_OUTPUT = REPO / "dist" / "sdk"
WHEEL_PATTERN = re.compile(r"^agentwatch_sdk-[0-9A-Za-z.+!_-]+-py3-none-any\.whl$")
EPOCH_PATTERN = re.compile(r"^[0-9]{1,12}$")
BUILD_TIMEOUT_SECONDS = 600
GIT_TIMEOUT_SECONDS = 30


class BuildError(Exception):
    """A build precondition or step failed; the message tells the operator what to do."""


def git(*arguments: str) -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", str(REPO), *arguments],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BuildError(f"could not run git: {error}") from error
    if completed.returncode != 0:
        raise BuildError(f"git {' '.join(arguments)} failed: {completed.stderr.strip()}")
    return completed.stdout.strip()


def source_date_epoch() -> str:
    configured = os.environ.get("SOURCE_DATE_EPOCH")
    if configured is not None:
        if not EPOCH_PATTERN.fullmatch(configured):
            raise BuildError("SOURCE_DATE_EPOCH must be whole seconds since the Unix epoch")
        return configured
    try:
        epoch = git("log", "-1", "--format=%ct")
    except BuildError as error:
        raise BuildError(
            f"{error}. Set SOURCE_DATE_EPOCH (seconds since the Unix epoch) to build outside a "
            "git checkout; the wheel is not reproducible without a fixed clock."
        ) from error
    if not EPOCH_PATTERN.fullmatch(epoch):
        raise BuildError("git did not report a commit time; set SOURCE_DATE_EPOCH")
    return epoch


def built_from_commit() -> str:
    """HEAD, marked `-dirty` when the SDK sources differ from it (the build is then not of HEAD)."""
    try:
        commit = git("rev-parse", "HEAD")
        changed = git("status", "--porcelain", "--", "packages/sdk-python")
    except BuildError:
        return "unknown"
    return f"{commit}-dirty" if changed else commit


def wheel_facts(wheel: Path) -> tuple[str, str]:
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata = Parser().parsestr(archive.read(name).decode("utf-8"))
    return metadata["Version"], metadata["Requires-Python"]


def toolchain(wheel: Path) -> str:
    """The uv version and the build backend recorded in the wheel, for the build log."""
    try:
        uv_version = subprocess.run(
            ["uv", "--version"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        uv_version = "uv (version unknown)"
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/WHEEL"))
        generator = next(
            (
                line
                for line in archive.read(name).decode("utf-8").splitlines()
                if line.startswith("Generator:")
            ),
            "Generator: unknown",
        )
    return f"{uv_version}; {generator.removeprefix('Generator: ')}"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_wheel(scratch: Path, epoch: str) -> Path:
    environment = os.environ.copy()
    environment["SOURCE_DATE_EPOCH"] = epoch
    try:
        completed = subprocess.run(
            ["uv", "build", "--package", SDK_PACKAGE, "--wheel", "--out-dir", str(scratch)],
            cwd=REPO,
            env=environment,
            capture_output=True,
            text=True,
            timeout=BUILD_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise BuildError(
            f"uv build did not finish within {BUILD_TIMEOUT_SECONDS} seconds"
        ) from error
    if completed.returncode != 0:
        raise BuildError(f"uv build failed:\n{completed.stderr.strip()}")
    wheels = sorted(scratch.glob("*.whl"))
    if len(wheels) != 1 or not WHEEL_PATTERN.fullmatch(wheels[0].name):
        raise BuildError(f"expected one agentwatch_sdk wheel, found {[w.name for w in wheels]}")
    return wheels[0]


def publish(output: Path, wheel: Path, manifest: dict[str, object]) -> None:
    """Move the wheel, then the manifest, into place; each move is atomic on one filesystem."""
    destination = output / wheel.name
    os.replace(wheel, destination)
    manifest_scratch = wheel.parent / "manifest.json"
    manifest_scratch.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.replace(manifest_scratch, output / "manifest.json")
    # Superseded wheels would never be served (the manifest names exactly one); drop them.
    for older in output.glob("agentwatch_sdk-*.whl"):
        if older.name != wheel.name:
            older.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="default: dist/sdk")
    arguments = parser.parse_args()
    output: Path = arguments.output.resolve()
    try:
        if shutil.which("uv") is None:
            raise BuildError(
                "uv is required to build the SDK wheel; install it from https://docs.astral.sh/uv/"
            )
        epoch = source_date_epoch()
        output.mkdir(parents=True, exist_ok=True)
        # The scratch directory is a sibling of the files it will become, so the final move
        # never crosses a filesystem and stays atomic.
        with tempfile.TemporaryDirectory(prefix=".sdk-build-", dir=output) as scratch_name:
            wheel = build_wheel(Path(scratch_name), epoch)
            version, requires_python = wheel_facts(wheel)
            manifest = {
                "filename": wheel.name,
                "version": version,
                "sha256": sha256_of(wheel),
                "size_bytes": wheel.stat().st_size,
                "requires_python": requires_python,
                "built_from_commit": built_from_commit(),
            }
            used_toolchain = toolchain(wheel)
            publish(output, wheel, manifest)
    except BuildError as error:
        print(f"build_sdk_wheel: {error}", file=sys.stderr)
        return 1
    print(f"{manifest['filename']}  sha256={manifest['sha256']}")
    print(f"toolchain: {used_toolchain} (SOURCE_DATE_EPOCH={epoch})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
