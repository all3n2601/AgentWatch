"""Versioned manual concurrency policy: read the active policy, list history, record changes."""

from typing import Annotated

from agentwatch_sdk.live import MAX_CURSOR, ErrorResponse
from agentwatch_sdk.policy import PolicyChange, PolicyChangeResult, PolicyPage, PolicyVersion
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from agentwatch_worker.auth import (
    AUTH_ERRORS,
    PLATFORM_KINDS,
    Principal,
    require_platform,
    require_policy_reader,
)
from agentwatch_worker.live_limits import BODY_TIMEOUT_SECONDS, MAX_BODY_BYTES
from agentwatch_worker.policy_store import (
    InvalidRestoreError,
    PolicyStore,
    UnsupportedTargetError,
    without_operator_detail,
)
from agentwatch_worker.store import ConflictError

UNSUPPORTED_TARGET = {
    404: {"model": ErrorResponse, "description": "Unsupported policy target"},
}
WRITE_ERRORS = {
    400: {"model": ErrorResponse, "description": "Unparseable body or invalid Content-Length"},
    408: {
        "model": ErrorResponse,
        "description": f"Policy body upload exceeds {BODY_TIMEOUT_SECONDS} seconds",
    },
    409: {
        "model": ErrorResponse,
        "description": "Stale expected_version or request_id reused with a different change",
    },
    413: {"model": ErrorResponse, "description": f"Policy body exceeds {MAX_BODY_BYTES} bytes"},
}

router = APIRouter(
    prefix="/v1/policies/concurrency",
    tags=["concurrency policy"],
    # Project-level policy: enterprises never change it, and only the active version is readable
    # beyond the platform (by SDK keys, see `get_active_policy`). Each route names its own
    # dependency, which also runs before body validation, so an unauthenticated request is a
    # 401, never a 422.
    responses={
        **AUTH_ERRORS,
        422: {
            "model": ErrorResponse,
            "description": "Invalid request, limits or restore source",
        },
        500: {"model": ErrorResponse, "description": "Unexpected internal storage failure"},
        503: {
            "model": ErrorResponse,
            "description": "Database unavailable or statement/lock timeout",
        },
    },
)


def store(request: Request) -> PolicyStore:
    return PolicyStore(request.app.state.store)


# The service enforces nothing itself; agent runners do, per process (O03, ADR 0010).
ENFORCEMENT_NOTE = (
    "The service stores and versions policy only. Agent runner processes that read it limit "
    "their own model requests and test jobs (per process, not globally); a stored version or "
    "run link is not evidence that any work was limited."
)


@router.get(
    "/{target}",
    response_model=PolicyVersion,
    responses=UNSUPPORTED_TARGET,
    description="The active policy version; version 0 is the no-limit baseline. Platform "
    "principals and SDK keys may read it, because an agent runner reads it before it starts; "
    "`operator`, `reason` and `request_id` are platform operator context and are null for an SDK "
    f"key. {ENFORCEMENT_NOTE}",
)
def get_active_policy(
    target: str, request: Request, caller: Annotated[Principal, Depends(require_policy_reader)]
):
    try:
        version = store(request).active(target)
    except UnsupportedTargetError as error:
        raise HTTPException(404, str(error)) from error
    return version if caller.kind in PLATFORM_KINDS else without_operator_detail(version)


@router.get(
    "/{target}/versions",
    response_model=PolicyPage,
    responses=UNSUPPORTED_TARGET,
    dependencies=[Depends(require_platform)],
    description=f"Policy history newest first, ending with the version 0 baseline. {ENFORCEMENT_NOTE}",
)
def list_policy_versions(
    target: str,
    request: Request,
    before: int | None = Query(None, ge=0, le=MAX_CURSOR),
    limit: int = Query(50, ge=1, le=100),
):
    try:
        return store(request).history(target, before, limit)
    except UnsupportedTargetError as error:
        raise HTTPException(404, str(error)) from error


@router.post(
    "/{target}/versions",
    status_code=201,
    dependencies=[Depends(require_platform)],
    response_model=PolicyChangeResult,
    responses={**WRITE_ERRORS, **UNSUPPORTED_TARGET, 200: {"model": PolicyChangeResult}},
    description="Append a set, disable or restore version and link it to open coding-agent "
    f"runs; an identical retry returns 200. {ENFORCEMENT_NOTE}",
)
def change_policy(target: str, change: PolicyChange, request: Request, response: Response):
    try:
        result = store(request).change(target, change)
    except UnsupportedTargetError as error:
        raise HTTPException(404, str(error)) from error
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except InvalidRestoreError as error:
        raise HTTPException(422, str(error)) from error
    response.status_code = 201 if result["created"] else 200
    return result
