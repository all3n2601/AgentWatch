"""A read-only HTTP reader of Docker containers' cgroup v2 `cpu.pressure` (ADR 0022).

The agent runner runs in a WSL2 distribution, and Docker Desktop's containers run in another
one with its own cgroup namespace, so no runner process can open a container's cgroup files.
This reader runs as the Compose service `model-server-cgroup-reader` in the host cgroup
namespace (`cgroup: host`), where every container's cgroup is visible read-only, and publishes
one route on loopback:

    GET /v1/containers/<64 lowercase hex characters>/cpu.pressure

200 returns `{"container_id", "cgroup_path", "cgroup_id", "cpu_pressure"}`: the file's text as
read (at most `MAX_PRESSURE_BYTES`) and the cgroup directory's inode number, which is the
kernel's cgroup ID and changes when the container's cgroup is recreated (a restart). Errors
return `{"error", "detail"}` with `invalid_request` (400), `not_found` (404: no such cgroup or
route), `psi_unsupported` (404: the cgroup has no `cpu.pressure`) or `read_failed` (503).
Parsing and validation stay with the runner (`agentwatch_agent.model_server_cgroup`).

It reads only the two cgroup layouts Docker uses (`CGROUP_LAYOUTS`), never a path taken from
the request, and it runs standalone in a stock Python image: the standard library only, no
AgentWatch import.
"""

import argparse
import json
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROUTE = re.compile(r"/v1/containers/([^/]+)/cpu\.pressure")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
# Docker's cgroupfs driver (Docker Desktop) and its systemd driver (most Linux hosts).
CGROUP_LAYOUTS = ("docker/{container_id}", "system.slice/docker-{container_id}.scope")
MAX_PRESSURE_BYTES = 4096
# Seconds a client connection may stay idle before the handler drops it.
CLIENT_TIMEOUT_SECONDS = 5
DEFAULT_PORT = 8000


class ReadError(Exception):
    def __init__(self, status: HTTPStatus, error: str, detail: str):
        super().__init__(detail)
        self.status, self.error, self.detail = status, error, detail


def _read_file(directory: int) -> bytes:
    try:
        descriptor = os.open("cpu.pressure", os.O_RDONLY, dir_fd=directory)
    except FileNotFoundError as missing:
        raise ReadError(
            HTTPStatus.NOT_FOUND,
            "psi_unsupported",
            "the cgroup has no cpu.pressure (PSI is not enabled for cgroups)",
        ) from missing
    try:
        return os.read(descriptor, MAX_PRESSURE_BYTES + 1)
    finally:
        os.close(descriptor)


def read_container_pressure(cgroup_root: str, container_id: str) -> dict:
    """The container's `cpu.pressure` text and cgroup ID, or a ReadError saying why not.

    The directory is opened once and the file is read relative to it, so the cgroup ID and
    the text describe the same cgroup even if the container restarts in between.
    """
    if not CONTAINER_ID.fullmatch(container_id):
        raise ReadError(
            HTTPStatus.BAD_REQUEST,
            "invalid_request",
            "a container ID is 64 lowercase hexadecimal characters",
        )
    for layout in CGROUP_LAYOUTS:
        relative = layout.format(container_id=container_id)
        try:
            directory = os.open(os.path.join(cgroup_root, relative), os.O_RDONLY | os.O_DIRECTORY)
        except FileNotFoundError:
            continue
        except OSError as error:
            raise ReadError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "read_failed",
                f"the cgroup directory could not be opened ({type(error).__name__})",
            ) from error
        try:
            cgroup_id = os.fstat(directory).st_ino
            data = _read_file(directory)
        except OSError as error:
            # A cgroup removed while open reads as ENODEV: the container stopped meanwhile.
            raise ReadError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "read_failed",
                f"cpu.pressure could not be read ({type(error).__name__})",
            ) from error
        finally:
            os.close(directory)
        if len(data) > MAX_PRESSURE_BYTES:
            raise ReadError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "read_failed",
                f"cpu.pressure is longer than {MAX_PRESSURE_BYTES} bytes",
            )
        try:
            text = data.decode("ascii")
        except UnicodeDecodeError as error:
            raise ReadError(
                HTTPStatus.SERVICE_UNAVAILABLE, "read_failed", "cpu.pressure is not ASCII text"
            ) from error
        return {
            "container_id": container_id,
            "cgroup_path": relative,
            "cgroup_id": cgroup_id,
            "cpu_pressure": text,
        }
    raise ReadError(
        HTTPStatus.NOT_FOUND,
        "not_found",
        "no cgroup exists for this container (stopped, recreated, or another cgroup layout)",
    )


def handler_class(cgroup_root: str) -> type[BaseHTTPRequestHandler]:
    class PressureHandler(BaseHTTPRequestHandler):
        server_version = "agentwatch-cgroup-reader"
        sys_version = ""
        timeout = CLIENT_TIMEOUT_SECONDS

        def do_GET(self) -> None:
            match = ROUTE.fullmatch(self.path)
            try:
                if match is None:
                    raise ReadError(HTTPStatus.NOT_FOUND, "not_found", "unknown route")
                body = read_container_pressure(cgroup_root, match[1])
                status = HTTPStatus.OK
            except ReadError as error:
                body, status = {"error": error.error, "detail": error.detail}, error.status
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            # One request per model-call edge: logging each would only fill the container log.
            pass

    return PressureHandler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    # Every interface inside the container; Compose publishes the port on host loopback only.
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cgroup-root", default="/sys/fs/cgroup")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), handler_class(args.cgroup_root))
    server.daemon_threads = True
    with server:
        server.serve_forever()


if __name__ == "__main__":
    main()
