"""Request principals, tenant scope and the worker auth mode.

A request resolves to one Principal: an enterprise member, an SDK key, a platform
admin or the platform service. The Principal decides which enterprise's rows a route
may read or write. Presented credentials are never echoed in a response or a log.
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from agentwatch_sdk.live import ErrorResponse
from fastapi import Depends, HTTPException, Query, Request

from agentwatch_worker.identity_store import API_KEY_PREFIX, SESSION_TOKEN_PREFIX

AUTH_MODE_VARIABLE = "AGENTWATCH_AUTH_MODE"
SERVICE_TOKEN_VARIABLE = "AGENTWATCH_SERVICE_TOKEN"
MIN_SERVICE_TOKEN_LENGTH = 16
# Real tokens are far shorter; the bound keeps hashing and comparison work trivial.
MAX_PRESENTED_TOKEN_LENGTH = 512
UNASSIGNED = "unassigned"
BEARER_SCHEME = "bearer"

PLATFORM_KINDS = ("platform_admin", "platform_service")

# Documented on every guarded router so the published OpenAPI states the credential contract.
AUTH_ERRORS = {
    401: {
        "model": ErrorResponse,
        "description": "Credential absent, malformed, unknown, revoked or expired",
    },
    403: {
        "model": ErrorResponse,
        "description": "Principal not allowed on this route, or its enterprise is suspended "
        "(a deactivated user's sessions are revoked, so its tokens get 401)",
    },
}


@dataclass(frozen=True)
class Scope:
    kind: Literal["enterprise", "unassigned", "all"]
    enterprise_id: UUID | None = None

    def predicate(self, column: str = "enterprise_id") -> tuple[str, tuple[object, ...]]:
        """Return a SQL fragment and its parameters; `column` must be a trusted identifier."""
        if self.kind == "enterprise":
            return f"{column} = %s", (self.enterprise_id,)
        if self.kind == "unassigned":
            return f"{column} IS NULL", ()
        return "TRUE", ()


@dataclass(frozen=True)
class Principal:
    kind: Literal["member", "sdk_key", "platform_admin", "platform_service"]
    user_id: UUID | None
    enterprise_id: UUID | None
    key_id: UUID | None

    def read_scope(self, enterprise: str | None) -> Scope:
        """Return the rows this principal may read.

        Members and keys are pinned to their own enterprise and ignore `enterprise`.
        Platform principals read everything, the unassigned rows or one enterprise.
        """
        if self.kind in ("member", "sdk_key"):
            return Scope("enterprise", self.enterprise_id)
        if enterprise is None:
            return Scope("all")
        if enterprise == UNASSIGNED:
            return Scope("unassigned")
        try:
            parsed = UUID(enterprise)
        except ValueError:
            parsed = None
        # UUID() also accepts braces, a urn: prefix and unhyphenated hex; only the canonical
        # hyphenated form is a valid filter value.
        if parsed is None or str(parsed) != enterprise.lower():
            raise ValueError("enterprise must be 'unassigned' or an enterprise UUID")
        return Scope("enterprise", parsed)

    def write_enterprise_id(self) -> UUID | None:
        """Return the enterprise that owns new rows; platform principals own none."""
        if self.kind in ("member", "sdk_key"):
            return self.enterprise_id
        return None


@dataclass(frozen=True)
class AuthConfig:
    mode: Literal["required", "open"]
    service_token: str | None

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> AuthConfig:
        requested = environ.get(AUTH_MODE_VARIABLE, "required")
        if requested == "required":
            mode: Literal["required", "open"] = "required"
        elif requested == "open":
            mode = "open"
        else:
            raise ValueError(f"{AUTH_MODE_VARIABLE} must be 'required' or 'open'")
        service_token = environ.get(SERVICE_TOKEN_VARIABLE) or None
        if service_token is not None and len(service_token) < MIN_SERVICE_TOKEN_LENGTH:
            raise ValueError(
                f"{SERVICE_TOKEN_VARIABLE} must be at least {MIN_SERVICE_TOKEN_LENGTH} characters"
            )
        return cls(mode=mode, service_token=service_token)


def unauthenticated() -> HTTPException:
    """One response for absent, malformed, unknown, revoked and expired credentials."""
    return HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def suspended() -> HTTPException:
    return HTTPException(status_code=403, detail="Account suspended")


def bearer_token(request: Request) -> str | None:
    """Return the presented bearer token, None when no Authorization header was sent.

    A header that is not exactly `Bearer <one token>` within the length bound is a 401.
    """
    values = request.headers.getlist("authorization")
    if not values:
        return None
    if len(values) != 1:
        raise unauthenticated()
    parts = values[0].split()
    if len(parts) != 2 or parts[0].lower() != BEARER_SCHEME:
        raise unauthenticated()
    token = parts[1]
    if len(token) > MAX_PRESENTED_TOKEN_LENGTH:
        raise unauthenticated()
    return token


def is_service_token(token: str, service_token: str | None) -> bool:
    if service_token is None:
        return False
    try:
        return hmac.compare_digest(token.encode("utf-8"), service_token.encode("utf-8"))
    except UnicodeEncodeError:
        return False


SERVICE_PRINCIPAL = Principal("platform_service", None, None, None)


def principal(request: Request) -> Principal:
    """Resolve the request's credentials to a Principal or raise 401/403."""
    config: AuthConfig = request.app.state.auth
    token = bearer_token(request)
    if token is None:
        if config.mode == "open":
            return SERVICE_PRINCIPAL
        raise unauthenticated()
    if is_service_token(token, config.service_token):
        return SERVICE_PRINCIPAL
    identity = request.app.state.identity
    if token.startswith(SESSION_TOKEN_PREFIX):
        session = identity.resolve_session(token)
        if session is None:
            raise unauthenticated()
        if session["enterprise_status"] == "suspended" or session["user_status"] == "deactivated":
            raise suspended()
        kind = "platform_admin" if session["role"] == "platform_admin" else "member"
        return Principal(kind, session["user_id"], session["enterprise_id"], None)
    if token.startswith(API_KEY_PREFIX):
        key = identity.resolve_key(token)
        if key is None:
            raise unauthenticated()
        if key["enterprise_status"] == "suspended":
            raise suspended()
        return Principal("sdk_key", None, key["enterprise_id"], key["key_id"])
    raise unauthenticated()


def forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden")


def require_platform(p: Annotated[Principal, Depends(principal)]) -> Principal:
    if p.kind not in PLATFORM_KINDS:
        raise forbidden()
    return p


def require_admin(p: Annotated[Principal, Depends(principal)]) -> Principal:
    if p.kind != "platform_admin":
        raise forbidden()
    return p


def require_session(p: Annotated[Principal, Depends(principal)]) -> Principal:
    if p.kind not in ("member", "platform_admin"):
        raise forbidden()
    return p


def require_member(p: Annotated[Principal, Depends(principal)]) -> Principal:
    """An enterprise member only: SDK keys, platform admins and the service are refused."""
    if p.kind != "member" or p.enterprise_id is None:
        raise forbidden()
    return p


Caller = Annotated[Principal, Depends(principal)]
# Platform principals may narrow reads to one enterprise or to unassigned runs; members and
# keys are pinned to their own enterprise and the value is ignored for them.
EnterpriseFilter = Annotated[str | None, Query(max_length=36)]


def read_scope(caller: Principal, enterprise: str | None) -> Scope:
    """Return the caller's read scope, or a 422 for a malformed enterprise filter."""
    try:
        return caller.read_scope(enterprise)
    except ValueError as error:
        raise HTTPException(422, "Invalid enterprise filter") from error
