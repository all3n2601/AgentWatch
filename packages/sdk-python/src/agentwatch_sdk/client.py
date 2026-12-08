"""Synchronous producer client. Retry with the same identities after uncertain outcomes."""

import math
import os
import re
from collections.abc import Iterable
from email.message import Message
from typing import get_args
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from agentwatch_sdk.analysis import PathReport, SlowRunReport
from agentwatch_sdk.live import (
    MAX_CURSOR,
    MAX_RUN_SEARCH_LENGTH,
    BatchResult,
    ChangeResult,
    CreateResult,
    LiveBatch,
    LiveModel,
    ResponseModel,
    RunChange,
    RunCreate,
    RunPage,
    RunSnapshot,
    RunStateCounts,
    State,
    WhoAmI,
)
from agentwatch_sdk.policy import (
    PolicyChange,
    PolicyChangeResult,
    PolicyPage,
    PolicyVersion,
    RunPolicy,
)

MAX_RESPONSE_BYTES = 8_388_608
RUN_STATES = frozenset(get_args(State))
API_KEY_VARIABLE = "AGENTWATCH_API_KEY"
API_URL_VARIABLE = "AGENTWATCH_API_URL"
# Visible ASCII only: a space, control character or non-ASCII byte in a header value is either
# rejected by the HTTP stack or lets a pasted newline smuggle in a second header.
MAX_API_KEY_CHARACTERS = 512
API_KEY_PATTERN = re.compile(rf"[\x21-\x7e]{{1,{MAX_API_KEY_CHARACTERS}}}")
POLICY_TARGET_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def _policy_path(target: str) -> str:
    if type(target) is not str or POLICY_TARGET_PATTERN.fullmatch(target) is None:
        raise ValueError("Invalid policy target")
    return f"/v1/policies/concurrency/{target}"


class AgentWatchAuthError(HTTPError):
    """The worker answered 401 or 403. An HTTPError, so callers that branch on `code` still work.

    The message names the status and where the key comes from, never the key itself. When the
    request was redirected (`url` differs from `requested_url`) it says so: the key is not
    forwarded across a redirect, so a plain http address that a proxy sends to https ends here
    with a 401 that is not the key's fault.
    """

    def __init__(self, url: str, status: int, key_sent: bool, requested_url: str | None = None):
        if status == 401:
            problem = (
                "rejected the API key (unknown, revoked or expired)"
                if key_sent
                else "requires an API key, but no API key was sent"
            )
        else:
            problem = (
                "refused the request: the API key's enterprise is suspended or the key may not "
                "use this route"
                if key_sent
                else "refused the request, and no API key was sent"
            )
        if requested_url is not None and url != requested_url:
            # The rejection came from the redirect target, which never saw the key.
            problem = f"answered {status} to a redirected request"
            advice = _redirect_advice(url, requested_url, key_sent)
        else:
            advice = (
                f"Set {API_KEY_VARIABLE} or pass api_key= with a current SDK key from "
                "Settings > SDK keys."
            )
        super().__init__(url, status, f"AgentWatch {problem}. {advice}", Message(), None)


def _redirect_advice(final_url: str, requested_url: str, key_sent: bool) -> str:
    """Explain a redirected 401/403 using only the final URL's scheme, host and path.

    The query string and any userinfo are dropped so a redirect target cannot put a secret into
    an error message.
    """
    final = urlsplit(final_url)
    host = final.hostname or "?"
    if ":" in host:
        host = f"[{host}]"
    try:
        port = f":{final.port}" if final.port is not None else ""
    except ValueError:
        port = ""
    origin = f"{final.scheme}://{host}{port}"
    request_path = urlsplit(requested_url).path
    api_path = (
        final.path[: -len(request_path)]
        if request_path and final.path.endswith(request_path)
        else final.path
    )
    forwarded = "The API key was not forwarded to the new address. " if key_sent else ""
    return (
        f"The request was redirected to {origin}{final.path}. {forwarded}"
        f"Use {origin}{api_path.rstrip('/')} as AGENTWATCH_API_URL (or pass it as base_url)"
        f"{' and keep the same API key' if key_sent else ''}."
    )


def _checked_api_key(api_key: object, source: str) -> str:
    """The key as given, or ValueError naming `source`; the value is never echoed."""
    if type(api_key) is not str or API_KEY_PATTERN.fullmatch(api_key) is None:
        raise ValueError(
            f"{source} must be 1 to {MAX_API_KEY_CHARACTERS} visible ASCII characters without "
            "spaces; check it for a trailing newline or stray whitespace"
        )
    return api_key


def resolve_api_key(api_key: str | None = None) -> str | None:
    """`api_key`, else a non-empty `AGENTWATCH_API_KEY`, else None; invalid text is a ValueError."""
    if api_key is not None:
        return _checked_api_key(api_key, "api_key")
    if os.environ.get(API_KEY_VARIABLE):
        return _checked_api_key(os.environ[API_KEY_VARIABLE], API_KEY_VARIABLE)
    return None


def _checked_base_url(base_url: object, source: str) -> str:
    """The URL as given, or ValueError naming `source`; the value is never echoed.

    It may carry a secret (userinfo, a token in the query), so the message describes the rule
    that failed without quoting any part of the text, and the parser's own error is dropped.
    """
    problem = ValueError(
        f"{source} must be an http(s) URL such as https://host[:port][/path], with no username, "
        "password, query or fragment"
    )
    if (
        type(base_url) is not str
        or not base_url.isprintable()
        or any(character.isspace() for character in base_url)
        or "?" in base_url
        or "#" in base_url
    ):
        raise problem
    try:
        parts = urlsplit(base_url)
        port = parts.port
    except ValueError:
        raise problem from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
        or port == 0
    ):
        raise problem
    return base_url


def resolve_base_url(base_url: str | None = None) -> str:
    """`base_url`, else a non-blank `AGENTWATCH_API_URL`, else ValueError; no trailing slash.

    A blank variable counts as unset and surrounding whitespace (a newline copied from a file)
    is trimmed. There is no default address: the SDK talks to a self-hosted worker.
    """
    if base_url is not None:
        return _checked_base_url(base_url, "base_url").rstrip("/")
    from_environment = os.environ.get(API_URL_VARIABLE, "").strip()
    if from_environment:
        return _checked_base_url(from_environment, API_URL_VARIABLE).rstrip("/")
    raise ValueError(f"no worker URL: pass base_url or set {API_URL_VARIABLE}")


class LiveClient:
    """timeout_seconds bounds socket inactivity, not total request elapsed time.

    A peer continuously delivering small chunks can take longer. Response bytes are bounded;
    orchestration that needs a total deadline must enforce one outside this synchronous client.

    The worker address is `base_url`, else `AGENTWATCH_API_URL` (a blank variable counts as unset);
    with neither, construction raises ValueError. Either must be an http(s) URL without userinfo,
    query or fragment.

    The API key is `api_key`, else `AGENTWATCH_API_KEY` (an empty variable counts as unset), read
    once at construction; with neither, no Authorization header is sent. It is sent as a bearer
    token only to `base_url`, never forwarded across a redirect, and kept out of `repr`.
    """

    def __init__(
        self, base_url: str | None = None, timeout_seconds: float = 10, api_key: str | None = None
    ):
        if (
            isinstance(timeout_seconds, bool)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be finite and positive")
        self.base_url = resolve_base_url(base_url)
        self.timeout_seconds = timeout_seconds
        self._api_key = resolve_api_key(api_key)

    def __repr__(self) -> str:
        return (
            f"LiveClient(base_url={self.base_url!r}, timeout_seconds={self.timeout_seconds!r}, "
            f"api_key={'<set>' if self._api_key is not None else None})"
        )

    def _request[Model: ResponseModel](
        self, path: str, response_type: type[Model], payload: LiveModel | None = None
    ) -> Model:
        body = payload.model_dump_json().encode() if payload is not None else None
        request = Request(
            self.base_url + path, data=body, headers={"Content-Type": "application/json"}
        )
        if self._api_key is not None:
            # Unredirected: urllib copies ordinary headers onto a redirect, which could hand the
            # key to a host the operator never configured.
            request.add_unredirected_header("Authorization", f"Bearer {self._api_key}")
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                result = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            if error.code in (401, 403):
                error.close()  # release the connection before replacing the error
                requested_url = self.base_url + path
                raise AgentWatchAuthError(
                    error.url or requested_url, error.code, self._api_key is not None, requested_url
                ) from None
            raise
        if len(result) > MAX_RESPONSE_BYTES:
            raise ValueError("Live API response exceeds SDK limit")
        return response_type.model_validate_json(result)

    def create_run(self, registration: RunCreate) -> CreateResult:
        return self._request("/v1/live/runs", CreateResult, registration)

    def ingest(self, run_id: UUID, batch: LiveBatch) -> BatchResult:
        return self._request(f"/v1/live/runs/{UUID(str(run_id))}/records", BatchResult, batch)

    def change_state(self, run_id: UUID, change: RunChange) -> ChangeResult:
        return self._request(f"/v1/live/runs/{UUID(str(run_id))}/state", ChangeResult, change)

    def get_run(self, run_id: UUID, after: int = 0, limit: int = 256) -> RunSnapshot:
        if (
            type(after) is not int
            or type(limit) is not int
            or not 0 <= after <= MAX_CURSOR
            or not 1 <= limit <= 256
        ):
            raise ValueError("Invalid live record cursor/page size")
        return self._request(
            f"/v1/live/runs/{UUID(str(run_id))}?after={after}&limit={limit}", RunSnapshot
        )

    def list_runs(
        self,
        before: int | None = None,
        limit: int = 50,
        *,
        search: str | None = None,
        states: Iterable[str] = (),
        include_counts: bool = False,
    ) -> RunPage:
        """One page of runs, newest first. `search` matches a run id prefix or the task id or
        model label; `states` keeps only those recorded states. Pass the previous page's
        `next_cursor` as `before`, with the same filters, to continue."""
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or (before is not None and (type(before) is not int or not 1 <= before <= MAX_CURSOR))
        ):
            raise ValueError("Invalid live history cursor/page size")
        if search is not None and (type(search) is not str or len(search) > MAX_RUN_SEARCH_LENGTH):
            raise ValueError(f"Search text must be a string of at most {MAX_RUN_SEARCH_LENGTH}")
        if isinstance(states, str):
            raise TypeError("Pass states as a collection of state names")
        wanted = sorted(set(states))
        if any(state not in RUN_STATES for state in wanted):
            raise ValueError("Unknown live run state")
        params: list[tuple[str, str]] = [("limit", str(limit))]
        if before is not None:
            params.append(("before", str(before)))
        if search is not None:
            params.append(("q", search))
        params += [("state", state) for state in wanted]
        if include_counts:
            params.append(("include_counts", "true"))
        return self._request("/v1/live/runs?" + urlencode(params), RunPage)

    def get_policy(self, target: str = "coding-agent") -> PolicyVersion:
        return self._request(_policy_path(target), PolicyVersion)

    def list_policy_versions(
        self, target: str = "coding-agent", before: int | None = None, limit: int = 50
    ) -> PolicyPage:
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or (before is not None and (type(before) is not int or not 0 <= before <= MAX_CURSOR))
        ):
            raise ValueError("Invalid policy history cursor/page size")
        query = f"?limit={limit}" + (f"&before={before}" if before is not None else "")
        return self._request(_policy_path(target) + "/versions" + query, PolicyPage)

    def change_policy(
        self, change: PolicyChange, target: str = "coding-agent"
    ) -> PolicyChangeResult:
        return self._request(_policy_path(target) + "/versions", PolicyChangeResult, change)

    def get_run_policy(self, run_id: UUID) -> RunPolicy:
        return self._request(f"/v1/live/runs/{UUID(str(run_id))}/policy", RunPolicy)

    def whoami(self) -> WhoAmI:
        """The identity the worker resolves for this credential: its kind, enterprise and key.

        The enterprise is None for the platform service token and for open mode without a
        credential, whose runs are unassigned. A rejected key raises AgentWatchAuthError; the
        response never carries the token.
        """
        return self._request("/v1/live/whoami", WhoAmI)

    def run_state_counts(self) -> RunStateCounts:
        """Every run the credential may read, counted by state; not limited to one list page."""
        return self._request("/v1/live/runs/counts", RunStateCounts)

    def slow_runs(self) -> SlowRunReport:
        """Ended runs the credential may read that were unusually slow for their task, model
        server and limit setting, and where their extra seconds went."""
        return self._request("/v1/live/analysis/slow-runs", SlowRunReport)

    def run_paths(self, task: str | None = None, model_server: str | None = None) -> PathReport:
        """Tasks with their passed and failed counts and, for `task`, the most common passed and
        failed step paths side by side; `model_server` keeps runs on that server only."""
        params: list[tuple[str, str]] = []
        for name, value in (("task", task), ("model_server", model_server)):
            if value is not None:
                if type(value) is not str or not value.strip() or len(value) > 128:
                    raise ValueError(f"{name} must be a non-blank string of at most 128")
                params.append((name, value))
        query = "?" + urlencode(params) if params else ""
        return self._request("/v1/live/analysis/paths" + query, PathReport)
