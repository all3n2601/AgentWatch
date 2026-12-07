"""Sign-in, invites, password resets, the platform-admin API and enterprise SDK-key management.

Handlers are thin: they authorize through the dependencies in `auth`, validate the request
shape and delegate to IdentityStore. Secrets (session, invite and key tokens) appear only in
the response of the call that mints them, and those responses are `Cache-Control: no-store`.
Response models list their fields explicitly so a hash column can never reach a client.
"""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import anyio
import anyio.to_thread
from agentwatch_sdk.live import ErrorResponse
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from agentwatch_worker.auth import (
    AUTH_ERRORS,
    Principal,
    bearer_token,
    forbidden,
    require_admin,
    require_member,
    require_session,
    unauthenticated,
)
from agentwatch_worker.enterprise_profile import (
    EnterpriseProfile,
    ProfileTotals,
    profile_totals,
)
from agentwatch_worker.identity_limits import (
    AUTH_HASH_WAIT_SECONDS,
    LOGIN_FAILURE_WINDOW_SECONDS,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
)
from agentwatch_worker.identity_store import (
    SLUG_PATTERN,
    AuthFailedError,
    ConflictIdentityError,
    CurrentPasswordError,
    IdentityStore,
    InviteInvalidError,
    NotFoundError,
    RateLimitedError,
    ResetInvalidError,
    SessionInvalidError,
)
from agentwatch_worker.live_limits import BODY_TIMEOUT_SECONDS, IDENTITY_MAX_BODY_BYTES
from agentwatch_worker.request_text import RequestBody, clean_text

NO_STORE = {"Cache-Control": "no-store"}
MAX_NAME_LENGTH = 80
MIN_EMAIL_LENGTH = 3
MAX_EMAIL_LENGTH = 254
MAX_INVITE_TOKEN_LENGTH = 128
MAX_AUDIT_PAGE = 100
DEFAULT_AUDIT_PAGE = 50
# Audit event ids are PostgreSQL bigints; a larger cursor would be a database error.
MAX_AUDIT_CURSOR = 2**63 - 1
RATE_LIMIT_DETAIL = "Too many attempts; try again later"

# `app.state` holds the CapacityLimiter bounding concurrent argon2 work for the two
# unauthenticated routes. It is created in the lifespan because a limiter belongs to one
# event loop.
HASH_LIMITER_STATE = "auth_hash_limiter"


class AuthBusyError(RateLimitedError):
    """Every hashing slot stayed busy for the whole wait."""


async def identity_store(request: Request) -> IdentityStore:
    store: IdentityStore = request.app.state.identity
    return store


Identity = Annotated[IdentityStore, Depends(identity_store)]


def rate_limited(retry_after_seconds: int = LOGIN_FAILURE_WINDOW_SECONDS) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": RATE_LIMIT_DETAIL},
        headers={"Retry-After": str(math.ceil(retry_after_seconds))},
    )


async def identity_error_response(request: Request, error: Exception) -> JSONResponse:
    """The one mapping from store errors to HTTP responses.

    Store messages never carry the offending input; not-found and failed-sign-in answers are
    deliberately generic so they reveal nothing about which records exist.
    """
    del request
    if isinstance(error, AuthBusyError):
        return rate_limited(AUTH_HASH_WAIT_SECONDS)
    if isinstance(error, RateLimitedError):
        return rate_limited()
    if isinstance(error, NotFoundError):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if isinstance(error, ConflictIdentityError):
        return JSONResponse(status_code=409, content={"detail": str(error)})
    if isinstance(error, InviteInvalidError):
        return JSONResponse(status_code=400, content={"detail": "Invite is invalid or expired"})
    if isinstance(error, ResetInvalidError):
        return JSONResponse(status_code=400, content={"detail": "Reset link is invalid or expired"})
    if isinstance(error, AuthFailedError):
        return JSONResponse(status_code=401, content={"detail": "Invalid email or password"})
    if isinstance(error, CurrentPasswordError):
        # 400, not 401: the session is fine, so a client must not treat this as signed out.
        return JSONResponse(status_code=400, content={"detail": "Current password is incorrect"})
    if isinstance(error, SessionInvalidError):
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    raise error


@asynccontextmanager
async def hash_slot(request: Request) -> AsyncIterator[None]:
    """Hold one hashing slot, waiting at most AUTH_HASH_WAIT_SECONDS for it.

    Waiters are suspended coroutines, not parked threads, so a burst of unauthenticated
    requests cannot exhaust the shared thread pool that serves every other route.
    """
    limiter: anyio.CapacityLimiter = getattr(request.app.state, HASH_LIMITER_STATE)
    try:
        with anyio.fail_after(AUTH_HASH_WAIT_SECONDS):
            await limiter.acquire()
    except TimeoutError:
        raise AuthBusyError("Authentication is busy") from None
    try:
        yield
    finally:
        limiter.release()


def stored[Result](call: Callable[..., Result], *args: Any) -> Result:
    """Run a store call, turning its input-validation ValueError into a 422.

    Store validation messages describe the rule, never the rejected value. An encoding
    error is the one ValueError whose text does quote the input, so it gets a fixed message.
    """
    try:
        return call(*args)
    except UnicodeError:
        raise HTTPException(422, "Text contains characters that cannot be stored") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def stored_profile(profile: EnterpriseProfile) -> dict[str, Any]:
    """The JSON stored for a profile: only the fields the admin provided."""
    return profile.model_dump(mode="json", exclude_none=True)


def profile_view(row: dict[str, Any]) -> dict[str, Any]:
    """A stored profile row as the response: re-validated, with its cluster totals."""
    profile = None if row["profile"] is None else EnterpriseProfile.model_validate(row["profile"])
    return {
        **row,
        "profile": profile,
        "totals": None if profile is None else profile_totals(profile),
    }


def acting_user(caller: Principal) -> UUID:
    if caller.user_id is None:
        raise forbidden()
    return caller.user_id


Name = Annotated[
    str, StringConstraints(min_length=1, max_length=MAX_NAME_LENGTH), AfterValidator(clean_text)
]
Email = Annotated[
    str,
    StringConstraints(min_length=MIN_EMAIL_LENGTH, max_length=MAX_EMAIL_LENGTH),
    AfterValidator(clean_text),
]
Slug = Annotated[str, Field(pattern=SLUG_PATTERN.pattern)]
Role = Literal["platform_admin", "enterprise_member"]


class LoginRequest(RequestBody):
    # Not clean_text: the store treats hostile login text as an ordinary failed attempt.
    email: Annotated[
        str, StringConstraints(min_length=MIN_EMAIL_LENGTH, max_length=MAX_EMAIL_LENGTH)
    ]
    password: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PASSWORD_LENGTH)]


class AcceptInviteRequest(RequestBody):
    token: Annotated[str, StringConstraints(min_length=1, max_length=MAX_INVITE_TOKEN_LENGTH)]
    password: Annotated[
        str, StringConstraints(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    ]


class ResetPasswordRequest(AcceptInviteRequest):
    """Same shape as accepting an invite; a separate model keeps the contracts distinct."""


class ChangePasswordRequest(RequestBody):
    current_password: Annotated[
        str, StringConstraints(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    ]
    new_password: Annotated[
        str, StringConstraints(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    ]


class EnterpriseCreate(RequestBody):
    name: Name
    slug: Slug
    profile: EnterpriseProfile | None = Field(
        default=None,
        description="What the admin declares about the enterprise. Stored in the same "
        "transaction as the enterprise, so a profile that cannot be stored creates nothing.",
    )


class EnterpriseProfileReplace(RequestBody):
    profile: EnterpriseProfile
    expected_updated_at: datetime | None = Field(
        default=None,
        description="The `updated_at` the caller read, or null if it read no profile. A "
        "different value is refused with 409 instead of overwriting a newer edit.",
    )


class EnterpriseProfileOut(BaseModel):
    enterprise_id: UUID
    schema_version: int | None
    profile: EnterpriseProfile | None = Field(
        description="Null when no profile has been declared for this enterprise."
    )
    totals: ProfileTotals | None = Field(
        description="Sums of the declared clusters; null when there is no profile."
    )
    updated_at: datetime | None


class EnterpriseStatusChange(RequestBody):
    status: Literal["active", "suspended"]


class UserStatusChange(RequestBody):
    status: Literal["active", "deactivated"]
    revoke_keys: bool = Field(
        default=False,
        description="When deactivating, also revoke every active SDK key this user created. "
        "Keys belong to the enterprise; a key's creator is its only link to a user. Only "
        "allowed with status 'deactivated'.",
    )


class InviteCreate(RequestBody):
    email: Email
    role: Role
    enterprise_id: UUID | None = None


class KeyCreate(RequestBody):
    name: Name


class UserOut(BaseModel):
    user_id: UUID
    email: str
    role: Role
    status: Literal["active", "deactivated"]


class SessionOut(BaseModel):
    session_token: str
    expires_at: datetime
    user: UserOut


class EnterpriseRef(BaseModel):
    enterprise_id: UUID
    name: str
    status: Literal["active", "suspended"]


class MeOut(BaseModel):
    user: UserOut
    enterprise: EnterpriseRef | None


class EnterpriseOut(BaseModel):
    enterprise_id: UUID
    name: str
    slug: str
    status: Literal["active", "suspended"]
    created_at: datetime


class EnterpriseSummaryOut(EnterpriseOut):
    run_count: int
    last_run_at: datetime | None
    user_count: int
    active_key_count: int
    declared_gpu_count: int | None = Field(
        description="GPUs the admin declared in the enterprise profile (nodes times GPUs per "
        "node); null when no cluster is declared. Declared, not measured."
    )
    declared_node_count: int | None = Field(
        description="Nodes the admin declared in the enterprise profile; null when none."
    )


class EnterpriseListOut(BaseModel):
    enterprises: list[EnterpriseSummaryOut]


class AdminUserOut(UserOut):
    enterprise_id: UUID | None
    created_at: datetime


class UserListOut(BaseModel):
    users: list[AdminUserOut]


class UserStatusOut(AdminUserOut):
    keys_revoked: int = Field(
        description="SDK keys created by this user that this change revoked (0 unless "
        "revoke_keys was set)"
    )


class UserSessionsRevokedOut(AdminUserOut):
    sessions_revoked: int = Field(description="Live sessions of this user that were ended")


class PasswordChangedOut(BaseModel):
    other_sessions_revoked: int = Field(
        description="Live sessions of this user, other than the caller's, that were ended"
    )


class InviteOut(BaseModel):
    token: str
    email: str
    expires_at: datetime


class KeyOut(BaseModel):
    key_id: UUID
    enterprise_id: UUID
    name: str
    visible_prefix: str
    created_by: UUID | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class KeyListOut(BaseModel):
    keys: list[KeyOut]


class KeyCreatedOut(BaseModel):
    key_id: UUID
    name: str
    visible_prefix: str
    token: str


class AuditEventOut(BaseModel):
    event_id: int
    at: datetime
    actor_user_id: UUID | None
    enterprise_id: UUID | None
    action: str
    target: str | None
    detail: dict[str, Any]


class AuditPageOut(BaseModel):
    events: list[AuditEventOut]
    next_cursor: int | None


SHARED_ERRORS = {
    422: {"model": ErrorResponse, "description": "Invalid request"},
    500: {"model": ErrorResponse, "description": "Unexpected internal storage failure"},
    503: {"model": ErrorResponse, "description": "Database unavailable or statement timeout"},
}
BODY_ERRORS = {
    400: {"model": ErrorResponse, "description": "Unparseable body or invalid Content-Length"},
    408: {
        "model": ErrorResponse,
        "description": f"Request body upload exceeds {BODY_TIMEOUT_SECONDS} seconds",
    },
    413: {
        "model": ErrorResponse,
        "description": f"Request body exceeds {IDENTITY_MAX_BODY_BYTES} bytes",
    },
}
RATE_LIMITED = {
    429: {
        "model": ErrorResponse,
        "description": "Too many failed attempts or hashing capacity busy; see Retry-After",
    }
}
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Record not found"}}
CONFLICT = {409: {"model": ErrorResponse, "description": "Conflicts with existing state"}}

# Sign-in routes are open to callers without credentials; each route lists its own 401/403.
auth_router = APIRouter(prefix="/v1/auth", tags=["sign-in"], responses=SHARED_ERRORS)
admin_router = APIRouter(
    prefix="/v1/admin",
    tags=["platform admin"],
    dependencies=[Depends(require_admin)],
    responses={**AUTH_ERRORS, **SHARED_ERRORS},
)
enterprise_router = APIRouter(
    prefix="/v1/enterprise",
    tags=["enterprise keys"],
    dependencies=[Depends(require_member)],
    responses={**AUTH_ERRORS, **SHARED_ERRORS},
)

Admin = Annotated[Principal, Depends(require_admin)]
Member = Annotated[Principal, Depends(require_member)]
Session = Annotated[Principal, Depends(require_session)]


# Sign-in. login, accept-invite and reset-password are the only routes reachable without
# credentials; the last two are gated by a single-use token instead.


@auth_router.post(
    "/login",
    response_model=SessionOut,
    responses={
        **BODY_ERRORS,
        **RATE_LIMITED,
        401: {"model": ErrorResponse, "description": "Invalid email or password"},
    },
)
async def login(body: LoginRequest, request: Request, identity: Identity, response: Response):
    async with hash_slot(request):
        session = await anyio.to_thread.run_sync(stored, identity.login, body.email, body.password)
    response.headers.update(NO_STORE)
    return session


@auth_router.post(
    "/accept-invite",
    response_model=SessionOut,
    status_code=201,
    responses={
        **BODY_ERRORS,
        **RATE_LIMITED,
        **CONFLICT,
        400: {
            "model": ErrorResponse,
            "description": "Invite is invalid or expired, or the body is unparseable or has an "
            "invalid Content-Length",
        },
    },
)
async def accept_invite(
    body: AcceptInviteRequest, request: Request, identity: Identity, response: Response
):
    async with hash_slot(request):
        session = await anyio.to_thread.run_sync(
            stored, identity.accept_invite, body.token, body.password
        )
    response.headers.update(NO_STORE)
    return session


@auth_router.post(
    "/reset-password",
    response_model=SessionOut,
    status_code=201,
    responses={
        **BODY_ERRORS,
        **RATE_LIMITED,
        400: {
            "model": ErrorResponse,
            "description": "Reset link is invalid or expired, or the body is unparseable or has "
            "an invalid Content-Length",
        },
    },
)
async def reset_password(
    body: ResetPasswordRequest, request: Request, identity: Identity, response: Response
):
    async with hash_slot(request):
        session = await anyio.to_thread.run_sync(
            stored, identity.reset_password, body.token, body.password
        )
    response.headers.update(NO_STORE)
    return session


@auth_router.post(
    "/logout",
    status_code=204,
    dependencies=[Depends(require_session)],
    responses={**AUTH_ERRORS, **BODY_ERRORS},
)
def logout(request: Request, identity: Identity) -> Response:
    token = bearer_token(request)
    if token is None:
        raise unauthenticated()
    identity.logout(token)
    return Response(status_code=204)


@auth_router.post(
    "/change-password",
    response_model=PasswordChangedOut,
    dependencies=[Depends(require_session)],
    responses={
        **AUTH_ERRORS,
        **BODY_ERRORS,
        **RATE_LIMITED,
        400: {
            "model": ErrorResponse,
            "description": "Current password is incorrect (counted toward the sign-in "
            "lockout), or the body is unparseable or has an invalid Content-Length",
        },
    },
)
async def change_password(
    body: ChangePasswordRequest, request: Request, identity: Identity, response: Response
):
    """Change the caller's own password; the caller's session stays, every other one ends."""
    token = bearer_token(request)
    if token is None:
        raise unauthenticated()
    # Up to two argon2 operations (hash the new password, verify the current one).
    async with hash_slot(request):
        changed = await anyio.to_thread.run_sync(
            stored, identity.change_password, token, body.current_password, body.new_password
        )
    response.headers.update(NO_STORE)
    return changed


@auth_router.get("/me", response_model=MeOut, responses=AUTH_ERRORS)
def me(identity: Identity, caller: Session):
    if caller.user_id is None:
        raise unauthenticated()
    profile = identity.describe_user(caller.user_id)
    if profile is None:
        raise unauthenticated()
    enterprise = (
        None
        if profile["enterprise_id"] is None
        else {
            "enterprise_id": profile["enterprise_id"],
            "name": profile["enterprise_name"],
            "status": profile["enterprise_status"],
        }
    )
    return {"user": profile, "enterprise": enterprise}


# Platform admin.


@admin_router.get("/enterprises", response_model=EnterpriseListOut)
def list_enterprises(identity: Identity):
    return {"enterprises": identity.list_enterprises()}


@admin_router.post(
    "/enterprises",
    response_model=EnterpriseOut,
    status_code=201,
    responses={**BODY_ERRORS, **CONFLICT},
)
def create_enterprise(body: EnterpriseCreate, identity: Identity, caller: Admin):
    return stored(
        identity.create_enterprise,
        acting_user(caller),
        body.name,
        body.slug,
        None if body.profile is None else stored_profile(body.profile),
    )


@admin_router.get(
    "/enterprises/{enterprise_id}/profile",
    response_model=EnterpriseProfileOut,
    responses=NOT_FOUND,
)
def get_enterprise_profile(
    enterprise_id: UUID, identity: Identity, response: Response
) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return profile_view(identity.get_enterprise_profile(enterprise_id))


@admin_router.put(
    "/enterprises/{enterprise_id}/profile",
    response_model=EnterpriseProfileOut,
    responses={**BODY_ERRORS, **NOT_FOUND, **CONFLICT},
)
def put_enterprise_profile(
    enterprise_id: UUID,
    body: EnterpriseProfileReplace,
    identity: Identity,
    caller: Admin,
    response: Response,
) -> dict[str, Any]:
    response.headers.update(NO_STORE)
    return profile_view(
        stored(
            identity.put_enterprise_profile,
            acting_user(caller),
            enterprise_id,
            stored_profile(body.profile),
            body.expected_updated_at,
        )
    )


@admin_router.patch(
    "/enterprises/{enterprise_id}",
    response_model=EnterpriseOut,
    responses={**BODY_ERRORS, **NOT_FOUND},
)
def set_enterprise_status(
    enterprise_id: UUID, body: EnterpriseStatusChange, identity: Identity, caller: Admin
):
    return stored(identity.set_enterprise_status, acting_user(caller), enterprise_id, body.status)


@admin_router.get(
    "/enterprises/{enterprise_id}/keys", response_model=KeyListOut, responses=NOT_FOUND
)
def list_enterprise_keys(enterprise_id: UUID, identity: Identity):
    return {"keys": identity.list_keys_for_admin(enterprise_id)}


@admin_router.get("/users", response_model=UserListOut)
def list_users(identity: Identity, enterprise: UUID | None = None):
    return {"users": identity.list_users(enterprise)}


@admin_router.patch(
    "/users/{user_id}",
    response_model=UserStatusOut,
    responses={**BODY_ERRORS, **NOT_FOUND, **CONFLICT},
)
def set_user_status(user_id: UUID, body: UserStatusChange, identity: Identity, caller: Admin):
    actor = acting_user(caller)
    if body.status == "deactivated" and user_id == actor:
        raise HTTPException(409, "You cannot deactivate your own account")
    return stored(
        lambda: identity.set_user_status(actor, user_id, body.status, revoke_keys=body.revoke_keys)
    )


@admin_router.post(
    "/users/{user_id}/sessions/revoke",
    response_model=UserSessionsRevokedOut,
    responses={**BODY_ERRORS, **NOT_FOUND},
)
def revoke_user_sessions(user_id: UUID, identity: Identity, caller: Admin):
    """Sign a user out everywhere now; their password and any pending reset link are kept."""
    return identity.revoke_user_sessions(acting_user(caller), user_id)


@admin_router.post(
    "/users/{user_id}/password-reset",
    response_model=InviteOut,
    status_code=201,
    responses={**BODY_ERRORS, **NOT_FOUND, **CONFLICT},
)
def create_password_reset(user_id: UUID, identity: Identity, caller: Admin, response: Response):
    reset = stored(identity.create_password_reset, acting_user(caller), user_id)
    response.headers.update(NO_STORE)
    return reset


@admin_router.post(
    "/invites",
    response_model=InviteOut,
    status_code=201,
    responses={**BODY_ERRORS, **NOT_FOUND, **CONFLICT},
)
def create_invite(body: InviteCreate, identity: Identity, caller: Admin, response: Response):
    invite = stored(
        identity.create_invite, acting_user(caller), body.email, body.role, body.enterprise_id
    )
    response.headers.update(NO_STORE)
    return invite


@admin_router.post(
    "/keys/{key_id}/revoke", response_model=KeyOut, responses={**BODY_ERRORS, **NOT_FOUND}
)
def revoke_any_key(key_id: UUID, identity: Identity, caller: Admin):
    return identity.revoke_key(acting_user(caller), key_id, None)


@admin_router.get("/audit", response_model=AuditPageOut)
def audit(
    identity: Identity,
    before: Annotated[int | None, Query(gt=0, le=MAX_AUDIT_CURSOR)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_AUDIT_PAGE)] = DEFAULT_AUDIT_PAGE,
):
    return identity.audit(before, limit)


# Enterprise members manage their own enterprise's SDK keys.


def own_enterprise(caller: Principal) -> UUID:
    if caller.enterprise_id is None:
        raise forbidden()
    return caller.enterprise_id


@enterprise_router.get("/keys", response_model=KeyListOut)
def list_own_keys(identity: Identity, caller: Member):
    return {"keys": identity.list_keys(own_enterprise(caller))}


@enterprise_router.post(
    "/keys",
    response_model=KeyCreatedOut,
    status_code=201,
    responses={**BODY_ERRORS, **CONFLICT},
)
def create_own_key(body: KeyCreate, identity: Identity, caller: Member, response: Response):
    key = stored(identity.create_key, acting_user(caller), own_enterprise(caller), body.name)
    response.headers.update(NO_STORE)
    return key | {"name": body.name}


@enterprise_router.post(
    "/keys/{key_id}/revoke", response_model=KeyOut, responses={**BODY_ERRORS, **NOT_FOUND}
)
def revoke_own_key(key_id: UUID, identity: Identity, caller: Member):
    # A key of another enterprise is a NotFoundError, indistinguishable from a missing key.
    return identity.revoke_key(acting_user(caller), key_id, own_enterprise(caller))
