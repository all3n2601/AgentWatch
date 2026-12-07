"""Bound live request memory and upload time before JSON parsing."""

import asyncio

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agentwatch_worker.identity_limits import IDENTITY_API_PREFIXES

MAX_BODY_BYTES = 1_048_576
BODY_TIMEOUT_SECONDS = 10

# Legacy `POST /v1/runs` and `/v1/runs/{id}/telemetry` carry whole runs. The contract bounds a
# batch at 2,000 spans, 20,000 samples and 1,000 steps; with recorded-fixture-sized records
# (about 375 B per span, 300 B per sample, 0.7 KB per step) that ceiling is about 7.5 MB, and
# the largest run the repo records is about 11 KB. The cap is a bit over twice the ceiling, so
# it stops unbounded unauthenticated buffering without refusing a contract-valid run.
LEGACY_MAX_BODY_BYTES = 16 * 1_048_576
# Identity bodies are a few short strings (an email, a password, a name); the largest valid one
# is well under 1 KiB, so 16 KiB leaves room without letting unauthenticated callers buffer more.
IDENTITY_MAX_BODY_BYTES = 16 * 1_024
# An enterprise profile (company, people, up to 20 clusters, workloads, limits) is the one larger
# identity body: about 10 KiB when every field is filled in, so 64 KiB leaves room.
ENTERPRISE_PROFILE_MAX_BODY_BYTES = 64 * 1_024
ADMIN_ENTERPRISES_PATH = "/v1/admin/enterprises"
LIVE_BODY_PREFIXES = ("/v1/live/", "/v1/policies/")
LEGACY_RUNS_PATH = "/v1/runs"
WRITE_METHODS = {"POST", "PUT", "PATCH"}


def body_cap(path: str) -> tuple[int, str] | None:
    """The byte cap and the noun its 413 names for a path, or None when it is not bounded here."""
    if path.startswith(LIVE_BODY_PREFIXES):
        return MAX_BODY_BYTES, "Live request"
    if path == ADMIN_ENTERPRISES_PATH or (
        path.startswith(ADMIN_ENTERPRISES_PATH + "/") and path.endswith("/profile")
    ):
        return ENTERPRISE_PROFILE_MAX_BODY_BYTES, "Request"
    if path.startswith(IDENTITY_API_PREFIXES):
        return IDENTITY_MAX_BODY_BYTES, "Request"
    if path == LEGACY_RUNS_PATH or path.startswith(LEGACY_RUNS_PATH + "/"):
        return LEGACY_MAX_BODY_BYTES, "Request"
    return None


class LiveBodyLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = body_cap(scope["path"]) if scope["type"] == "http" else None
        if limit is None or scope["method"] not in WRITE_METHODS:
            await self.app(scope, receive, send)
            return
        cap, noun = limit
        body = bytearray()
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    length = int(value)
                    if length < 0:
                        raise ValueError("Negative Content-Length")
                except ValueError:
                    await JSONResponse({"detail": "Invalid Content-Length"}, 400)(
                        scope, receive, send
                    )
                    return
                if length > cap:
                    await JSONResponse({"detail": f"{noun} exceeds {cap} bytes"}, 413)(
                        scope, receive, send
                    )
                    return
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > cap:
                        await JSONResponse({"detail": f"{noun} exceeds {cap} bytes"}, 413)(
                            scope, receive, send
                        )
                        return
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await JSONResponse({"detail": "Live request body timed out"}, 408)(scope, receive, send)
            return

        async def replay() -> Message:
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)
