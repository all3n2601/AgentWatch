"""Check that a deployed worker reports the model its registry version carries.

The caller supplies the HTTP call (`Fetch`), so the check is testable without a network. Every
failure is returned as a problem string and nothing raises. A problem names the failed check
and the expected value (from the registration, never from the response); it never repeats the
token or any part of the response body, which could carry credentials.
"""

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPMessage
from typing import IO, TYPE_CHECKING

if TYPE_CHECKING:
    from decide import Lane

# (url, headers, timeout seconds) -> (HTTP status, body text)
Fetch = Callable[[str, Mapping[str, str], float], tuple[int, str]]

MODEL_STATUS_PATH = "/v1/live/attribution/model"
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_BODY_BYTES = 1_000_000
EXPECTED_STATE_BY_LANE = {"candidate": "ready_not_promoted", "production": "ready_promoted"}


@dataclass(frozen=True)
class ExpectedModel:
    state: str
    classifier_sha256: str
    calibration_version: str
    blocks_promotion: bool


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, so the bearer token is never re-sent to another location."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> None:
        return None  # urllib then raises the 3xx as an HTTPError


def default_fetch(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BODY_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(MAX_BODY_BYTES).decode("utf-8", "replace")


def expected_from_registration(registration: Mapping, lane: "Lane") -> ExpectedModel:
    """The model a lane's service must report, from the registration's `model` section."""
    model = registration.get("model")
    model = model if isinstance(model, Mapping) else {}
    sha256 = model.get("classifier_sha256")
    calibration = model.get("calibration_version")
    blocks_promotion = model.get("blocks_promotion")
    missing = [
        name
        for name, value, kind in (
            ("classifier_sha256", sha256, str),
            ("calibration_version", calibration, str),
            ("blocks_promotion", blocks_promotion, bool),
        )
        if not isinstance(value, kind)
    ]
    if missing:
        raise ValueError(f"registration model section lacks {', '.join(missing)}")
    return ExpectedModel(
        state=EXPECTED_STATE_BY_LANE[lane],
        classifier_sha256=str(sha256),
        calibration_version=str(calibration),
        blocks_promotion=bool(blocks_promotion),
    )


def check_model_status(
    fetch: Fetch,
    base_url: str,
    token: str,
    expected: ExpectedModel,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[str]:
    """GET the worker's model status and return what differs from `expected` (empty: pass)."""
    url = base_url.rstrip("/") + MODEL_STATUS_PATH
    try:
        status, body = fetch(url, {"Authorization": f"Bearer {token}"}, timeout_seconds)
    except Exception as error:  # noqa: BLE001 - any transport failure is a problem, never a raise
        # The type only: the message may quote the request, headers included.
        return [f"model status request failed: {type(error).__name__}"]
    if status != 200:
        return [f"model status request returned HTTP {status}, expected 200"]
    try:
        view = json.loads(body)
    except (ValueError, TypeError, RecursionError):  # bad text, a non-str body, absurd nesting
        return ["model status response is not valid JSON"]
    if not isinstance(view, dict):
        return ["model status response is not a JSON object"]
    identity = view.get("identity")
    if not isinstance(identity, dict):
        return ["model status response has no identity: no model pair is loaded"]

    problems = []
    if view.get("state") != expected.state:
        problems.append(f"model state is not {expected.state}")
    if identity.get("classifier_sha256") != expected.classifier_sha256:
        problems.append(f"classifier_sha256 is not {expected.classifier_sha256}")
    if identity.get("calibration_version") != expected.calibration_version:
        problems.append(f"calibration_version is not {expected.calibration_version}")
    if identity.get("blocks_promotion") is not expected.blocks_promotion:
        problems.append(f"blocks_promotion is not {str(expected.blocks_promotion).lower()}")
    return problems
