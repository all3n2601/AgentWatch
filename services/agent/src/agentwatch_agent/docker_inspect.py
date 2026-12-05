"""`docker inspect` one container, when Docker is reachable, without a shell.

`docker` is tried first, then `docker.exe` (Docker Desktop through WSL interop). Each attempt
is one bounded subprocess with list arguments. A missing Docker, a failed or timed-out inspect,
or a reply that is not one container's JSON object is reported with every reason, never
guessed. Used for vLLM's launch arguments (`vllm_launch`) and the model server container's
cgroup identity (`model_server_cgroup`).
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

DOCKER_EXECUTABLES = ("docker", "docker.exe")
DOCKER_INSPECT_TIMEOUT_SECONDS = 10.0
MAX_REASON_TEXT = 300
# Published host addresses a loopback endpoint reaches: loopback itself or every interface.
LOOPBACK_REACHABLE_HOST_IPS = frozenset({"", "0.0.0.0", "::", "127.0.0.1", "::1"})

Runner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class Inspected:
    """The first executable that answered and its raw output, or why none did."""

    executable: str | None
    stdout: str | None
    failures: tuple[str, ...]


def container_name(name: str) -> str:
    """A container name or ID to pass to docker, or ValueError: nonblank, never an option."""
    if not name.strip() or name != name.strip() or name.startswith("-"):
        raise ValueError(f"not a container name: {name!r}")
    return name


def _failure_text(executable: str, error: BaseException) -> str:
    detail = f"{type(error).__name__}: {error}"
    if isinstance(error, subprocess.CalledProcessError) and error.stderr:
        detail += f" ({str(error.stderr).strip()})"
    return f"{executable}: {detail}"[:MAX_REASON_TEXT]


def inspect_container(container: str, run: Runner = subprocess.run) -> Inspected:
    """`docker inspect` the container with each executable in turn; the first reply is used."""
    try:
        container_name(container)
    except ValueError as error:
        return Inspected(None, None, (str(error),))
    failures = []
    for executable in DOCKER_EXECUTABLES:
        # `--` ends docker's options, so the name is never read as one.
        command = [executable, "inspect", "--type", "container", "--", container]
        try:
            completed = run(
                command,
                capture_output=True,
                text=True,
                timeout=DOCKER_INSPECT_TIMEOUT_SECONDS,
                check=True,
            )
        # A missing executable is an OSError; a failed or timed-out inspect a SubprocessError;
        # output that is not UTF-8 raises UnicodeDecodeError, a ValueError.
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            failures.append(_failure_text(executable, error))
            continue
        return Inspected(executable, completed.stdout, tuple(failures))
    return Inspected(None, None, tuple(failures))


def container_document(stdout: str) -> dict | None:
    """The one container object in `docker inspect` output, or None if it is not exactly one."""
    try:
        document = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(document, list) or len(document) != 1 or not isinstance(document[0], dict):
        return None
    return document[0]


def int_or_none(text: str | None) -> int | None:
    """The integer a text spells, or None when it is absent or not one."""
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def published_ports(document: dict) -> list[dict]:
    """Each published port binding; a malformed entry is left out, never guessed."""
    network = document.get("NetworkSettings")
    ports = network.get("Ports") if isinstance(network, dict) else None
    if not isinstance(ports, dict):
        return []
    published = []
    for container_port, bindings in ports.items():
        for binding in bindings if isinstance(bindings, list) else []:
            if not isinstance(binding, dict) or not isinstance(binding.get("HostIp"), str):
                continue
            host_port = int_or_none(binding.get("HostPort"))
            if host_port is not None:
                published.append(
                    {
                        "container_port": container_port,
                        "host_ip": binding["HostIp"],
                        "host_port": host_port,
                    }
                )
    return published


def serves_port(published: list[dict], endpoint_port: int | None) -> bool | None:
    """Whether a binding publishes `endpoint_port` where loopback reaches it; None if unknown."""
    if endpoint_port is None:
        return None
    return any(
        binding["host_port"] == endpoint_port and binding["host_ip"] in LOOPBACK_REACHABLE_HOST_IPS
        for binding in published
    )
