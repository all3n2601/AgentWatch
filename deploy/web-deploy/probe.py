"""Check that a deployed web revision serves the sign-in page and guards the rest.

The caller supplies the HTTP call (`Fetch`), so the check is testable without a network. Every
failure is returned as a problem string and nothing raises. The checks need no credentials and no
worker call:

- `GET /login` answers HTTP 200 and its page names "AgentWatch";
- when sign-in is required, which is the web app's default (`AGENTWATCH_WEB_AUTH` unset or
  `required`), `GET /` answers HTTP 200 with the landing page (the proxy serves it to a visitor
  without a session), and `GET /runs` answers 307 to `/login` (or `/login?...`), which shows the
  rest of the app is guarded;
- when the service runs with `AGENTWATCH_WEB_AUTH=off`, `GET /` answers HTTP 200.

A problem names the failed check and the expected value, never the response body, a header value
or an exception message, any of which could quote something sensitive.
"""

import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPMessage
from typing import IO, Literal
from urllib.parse import urlsplit

AuthMode = Literal["required", "off"]

LOGIN_PATH = "/login"
ROOT_PATH = "/"
GUARDED_PATH = "/runs"  # a page behind sign-in: the proxy redirects a visitor without a session
LOGIN_MARKER = "AgentWatch"
LANDING_MARKER = "data-landing"  # set on the landing page's <main>, so a 200 is the right page
REDIRECT_STATUS = 307  # what NextResponse.redirect sends, and what proxy.ts uses
REQUEST_TIMEOUT_SECONDS = 30.0  # a cold start of the Next.js server can take several seconds
MAX_BODY_BYTES = 1_000_000
CHECK_ATTEMPTS = 6
CHECK_DELAY_SECONDS = 10.0
ALLOWED_HOST_SUFFIX = ".run.app"


@dataclass(frozen=True)
class FetchResponse:
    status: int
    location: str | None  # the Location header, when the response carried one
    body: str


# (url, timeout seconds) -> response; redirects are never followed
Fetch = Callable[[str, float], FetchResponse]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, so a redirect is inspected rather than followed."""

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


def default_fetch(url: str, timeout: float) -> FetchResponse:
    """GET `url` without credentials, following no redirect and reading a bounded body."""
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url, method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(MAX_BODY_BYTES).decode("utf-8", "replace")
            return FetchResponse(response.status, response.headers.get("Location"), body)
    except urllib.error.HTTPError as error:
        with error:
            body = error.read(MAX_BODY_BYTES).decode("utf-8", "replace")
            return FetchResponse(error.code, error.headers.get("Location"), body)


def is_checkable_url(url: str) -> bool:
    """Only an https Cloud Run address is probed, whatever a service description says."""
    parts = urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").endswith(ALLOWED_HOST_SUFFIX)


def _redirects_to_login(location: str | None, base_url: str) -> bool:
    """True for `/login` or `/login?...`, relative or on the host that answered; no other host."""
    if not location:
        return False
    target, base = urlsplit(location), urlsplit(base_url)
    if target.netloc and (target.scheme, target.netloc) != (base.scheme, base.netloc):
        return False
    return target.path == LOGIN_PATH


def _get(fetch: Fetch, url: str, label: str, timeout: float) -> tuple[FetchResponse | None, str]:
    try:
        return fetch(url, timeout), ""
    except Exception as error:  # noqa: BLE001 - any transport failure is a problem, never a raise
        # The type only: the message may quote the request.
        return None, f"GET {label} failed: {type(error).__name__}"


def check_web(
    fetch: Fetch,
    base_url: str,
    auth_mode: AuthMode,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> list[str]:
    """What differs from a healthy web revision at `base_url` (empty: pass)."""
    if not is_checkable_url(base_url):
        return ["the revision URL is not an https Cloud Run address, so it was not probed"]
    base = base_url.rstrip("/")
    problems: list[str] = []

    login, failure = _get(fetch, base + LOGIN_PATH, LOGIN_PATH, timeout)
    if login is None:
        problems.append(failure)
    elif login.status != 200:
        problems.append(f"GET {LOGIN_PATH} returned HTTP {login.status}, expected 200")
    elif LOGIN_MARKER not in login.body:
        problems.append(
            f"GET {LOGIN_PATH} answered 200 but the page does not contain {LOGIN_MARKER}"
        )

    root, failure = _get(fetch, base + ROOT_PATH, ROOT_PATH, timeout)
    if root is None:
        problems.append(failure)
    elif root.status != 200:
        expected = "sign-in is off" if auth_mode == "off" else "the landing page"
        problems.append(f"GET {ROOT_PATH} returned HTTP {root.status}, expected 200 ({expected})")
    elif auth_mode == "required" and LANDING_MARKER not in root.body:
        problems.append(
            f"GET {ROOT_PATH} answered 200 but it is not the landing page "
            "(sign-in may be off, or the wrong app is running)"
        )
    if auth_mode == "off":
        return problems

    guarded, failure = _get(fetch, base + GUARDED_PATH, GUARDED_PATH, timeout)
    if guarded is None:
        problems.append(failure)
    elif guarded.status != REDIRECT_STATUS:
        problems.append(
            f"GET {GUARDED_PATH} returned HTTP {guarded.status}, "
            f"expected {REDIRECT_STATUS} to {LOGIN_PATH}"
        )
    elif not _redirects_to_login(guarded.location, base_url):
        problems.append(f"GET {GUARDED_PATH} redirected somewhere other than {LOGIN_PATH}")
    return problems


def check_with_retries(
    fetch: Fetch,
    base_url: str,
    auth_mode: AuthMode,
    sleep: Callable[[float], None] = time.sleep,
    *,
    attempts: int = CHECK_ATTEMPTS,
    delay_seconds: float = CHECK_DELAY_SECONDS,
) -> tuple[list[str], int]:
    """Repeat the check for a revision that is still starting.

    Returns the last attempt's problems (empty: pass) and the number of attempts made. A URL that
    is not probeable is not retried: waiting cannot fix it.
    """
    problems: list[str] = []
    for attempt in range(1, attempts + 1):
        problems = check_web(fetch, base_url, auth_mode)
        if not problems or not is_checkable_url(base_url):
            return problems, attempt
        if attempt < attempts:
            sleep(delay_seconds)
    return problems, attempts
