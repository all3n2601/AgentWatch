"""Publish the drift and decay metric points to Cloud Monitoring as custom metrics.

Usage: python deploy/model-monitor/publish_metrics.py --metrics DIR/metrics.json --project PROJECT_ID
`metrics.json` is the list `run.py` writes (`alert.metric_points`) or `decay.py` writes for the
weekly decay check: objects with `metric` (`agentwatch/drift/<name>` or `agentwatch/decay/<name>`),
`value` and `labels`. All points go into one `timeSeries.create`
request. An empty list posts nothing and exits 0, because a verdict with no reading (for example
`no_reference`) must not become a measured zero. The command exits 1 when a point is invalid, the
access token cannot be had or the API refuses the write.

A partly written batch is possible: the API can accept some series of the request and reject
others, so a failed write may still have recorded some points, and the next run writes all of them
again. Metric descriptors are created by the first write, as GAUGE metrics with DOUBLE values (not
verified against the live API).

The access token comes from `gcloud auth print-access-token` through an injected `Runner` and goes
only into the request's Authorization header; it is never printed and never put in an error text.
The HTTP call is an injected `Post` (the driver's `post_json`: bounded, no redirects).
"""

import argparse
import importlib.util
import json
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent


def _load_by_path(name: str, path: Path) -> ModuleType:
    """Load a sibling module by path under its own name (no hyphenated folder on sys.path)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_run = _load_by_path("model_monitor_publish_run", HERE / "run.py")
Post = _run.Post
post_json = _run.post_json
Runner = _run.Runner
GcloudError = _run.GcloudError
gcloud_runner = _run.gcloud_runner

API_URL = "https://monitoring.googleapis.com/v3/projects/{project}/timeSeries"
METRIC_TYPE_PREFIX = "custom.googleapis.com/"
METRIC_NAME = re.compile(r"agentwatch/(?:drift|decay)/[a-z][a-z0-9_]{0,62}")
PROJECT_ID = re.compile(r"[a-z][a-z0-9-]{3,61}[a-z0-9]")
ERROR_STATUS = re.compile(r"[A-Z][A-Z_]{0,39}")  # a google.rpc.Code name such as PERMISSION_DENIED
TOKEN_COMMAND = ("gcloud", "auth", "print-access-token")
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_SERIES_PER_REQUEST = 200  # the timeSeries.create limit
MAX_LABEL_TEXT_CHARACTERS = 1024  # Cloud Monitoring's limit for a label value


class PublishError(RuntimeError):
    """Nothing was published; the message is safe to print (it never holds the token)."""


def _label_mapping(labels: object, where: str) -> dict[str, str]:
    if not isinstance(labels, dict) or not labels:
        raise PublishError(f"{where}: labels must be a non-empty mapping")
    for key, value in labels.items():
        valid = (
            isinstance(key, str)
            and isinstance(value, str)
            and key
            and 0 < len(value) <= MAX_LABEL_TEXT_CHARACTERS
        )
        if not valid:
            raise PublishError(f"{where}: labels must map non-empty strings to non-empty strings")
    return dict(labels)


def _validated(points: Sequence[object]) -> list[tuple[str, float, dict[str, str]]]:
    """(metric short name, value, labels) for each point, or PublishError for the first bad one."""
    checked: list[tuple[str, float, dict[str, str]]] = []
    seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    for index, entry in enumerate(points):
        where = f"point {index}"
        if not isinstance(entry, dict):
            raise PublishError(f"{where} is not an object")
        metric, value = entry.get("metric"), entry.get("value")
        if not isinstance(metric, str) or not METRIC_NAME.fullmatch(metric):
            raise PublishError(
                f"{where}: metric must be an agentwatch/drift/<name> or agentwatch/decay/<name> string"
            )
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            raise PublishError(f"{where}: value must be a finite number")
        labels = _label_mapping(entry.get("labels"), where)
        series_key = (metric, tuple(sorted(labels.items())))
        if series_key in seen:
            raise PublishError(f"{where}: the same metric and labels appear twice")
        seen.add(series_key)
        checked.append((metric, float(value), labels))
    return checked


def _end_time(now: datetime) -> str:
    if now.tzinfo is None:
        raise PublishError("the clock must give a timezone-aware time")
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usable_token(provider: Callable[[], str]) -> str:
    try:
        token = provider().strip()
    except PublishError:
        raise
    except Exception as error:  # noqa: BLE001 - the message may quote credentials
        raise PublishError(f"could not get an access token: {type(error).__name__}") from None
    if not token or any(character.isspace() or not character.isprintable() for character in token):
        raise PublishError("could not get an access token: it is empty or not a single value")
    return token


def _refusal(status: int, text: str, token: str) -> PublishError:
    """The error for a non-200 answer: the HTTP status and the API's status name, nothing else."""
    detail = ""
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        parsed = None
    error = parsed.get("error") if isinstance(parsed, dict) else None
    code = error.get("status") if isinstance(error, dict) else None
    if isinstance(code, str) and ERROR_STATUS.fullmatch(code):
        detail = f" ({code})"
    message = f"the Monitoring API returned HTTP {status}{detail}, expected 200"
    return PublishError(message.replace(token, "[redacted]"))


def publish(
    points: list[dict],
    *,
    project: str,
    now: datetime,
    post: Post,
    token_provider: Callable[[], str],
) -> int:
    """Write every point as a custom metric in one request; return how many were sent.

    No points means no request and no token. Any invalid point stops the whole batch before the
    token is requested, so a partial batch is never sent.
    """
    if not points:
        return 0
    if not PROJECT_ID.fullmatch(project):
        raise PublishError("the project is not a valid GCP project id")
    if len(points) > MAX_SERIES_PER_REQUEST:
        raise PublishError(f"more than {MAX_SERIES_PER_REQUEST} points in one request")
    checked = _validated(points)
    end_time = _end_time(now)
    token = _usable_token(token_provider)
    body = {
        "timeSeries": [
            {
                "metric": {"type": METRIC_TYPE_PREFIX + metric, "labels": labels},
                "resource": {"type": "global", "labels": {"project_id": project}},
                "points": [{"interval": {"endTime": end_time}, "value": {"doubleValue": value}}],
            }
            for metric, value, labels in checked
        ]
    }
    headers: Mapping[str, str] = {"Authorization": f"Bearer {token}"}
    try:
        status, text = post(API_URL.format(project=project), headers, body, REQUEST_TIMEOUT_SECONDS)
    except Exception as error:  # noqa: BLE001 - the message may quote the request, headers included
        raise PublishError(f"the Monitoring request failed: {type(error).__name__}") from None
    if status != 200:
        raise _refusal(status, text, token)
    return len(checked)


def _read_points(path: Path) -> list[dict]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PublishError(f"cannot read {path}: {type(error).__name__}") from None
    if not isinstance(loaded, list):
        raise PublishError(f"{path} is not a JSON list of points")
    return loaded


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner = gcloud_runner,
    post: Post = post_json,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    parser = argparse.ArgumentParser(
        prog="publish_metrics.py",
        description="Publish drift and decay metric points to Cloud Monitoring.",
    )
    parser.add_argument(
        "--metrics", required=True, type=Path, help="the metrics.json run.py or decay.py wrote"
    )
    parser.add_argument("--project", required=True, help="the GCP project id")
    args = parser.parse_args(argv)

    def token_provider() -> str:
        try:
            return runner(list(TOKEN_COMMAND))
        except GcloudError as error:
            raise PublishError(f"could not get an access token: {error}") from None

    try:
        points = _read_points(args.metrics)
        sent = publish(
            points, project=args.project, now=clock(), post=post, token_provider=token_provider
        )
    except PublishError as error:
        print(f"publishing metrics failed: {error}", file=sys.stderr)
        return 1
    if sent == 0:
        print("no metric points to publish")
    else:
        print(f"published {sent} metric points")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
