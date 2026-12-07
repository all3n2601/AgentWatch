"""Live transport: bounded JSON batches and cursor-based polling, separate from imports."""

from typing import Annotated, get_args
from uuid import UUID

from agentwatch_sdk.live import (
    MAX_CURSOR,
    MAX_RUN_SEARCH_LENGTH,
    TERMINAL_STATES,
    BatchResult,
    ChangeResult,
    CreateResult,
    ErrorResponse,
    LiveBatch,
    RunChange,
    RunCreate,
    RunPage,
    RunSnapshot,
    RunStateCounts,
    State,
    StepEvent,
    WhoAmI,
    WhoAmIEnterprise,
    WhoAmIKey,
)
from agentwatch_sdk.policy import RunPolicy
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response

from agentwatch_worker.attribution_api import attribute_after_ingest
from agentwatch_worker.auth import (
    AUTH_ERRORS,
    PLATFORM_KINDS,
    Caller,
    EnterpriseFilter,
    read_scope,
    unauthenticated,
)
from agentwatch_worker.identity_api import NO_STORE, Identity
from agentwatch_worker.live_limits import BODY_TIMEOUT_SECONDS, MAX_BODY_BYTES
from agentwatch_worker.live_run_filter import RunFilter, normalized_search
from agentwatch_worker.live_store import LiveStore, MissingRunError
from agentwatch_worker.policy_store import PolicyStore
from agentwatch_worker.store import ConflictError

WRITE_ERRORS = {
    400: {"model": ErrorResponse, "description": "Unparseable body or invalid Content-Length"},
    409: {
        "model": ErrorResponse,
        "description": "Identity, revision or lifecycle conflict; transaction rolled back",
    },
    413: {"model": ErrorResponse, "description": f"Live body exceeds {MAX_BODY_BYTES} bytes"},
    408: {
        "model": ErrorResponse,
        "description": f"Live body upload exceeds {BODY_TIMEOUT_SECONDS} seconds",
    },
}
# A state filter names each recorded state at most once.
RUN_STATE_COUNT = len(get_args(State))
MISSING_RUN = {404: {"model": ErrorResponse, "description": "Selected live run does not exist"}}

# Every live operation documents the same error set; the contract test checks the 422 entry.
LIVE_ERRORS = {
    **AUTH_ERRORS,
    422: {
        "model": ErrorResponse,
        "description": "Invalid request or semantic validation failure",
    },
    500: {"model": ErrorResponse, "description": "Unexpected internal storage failure"},
    503: {
        "model": ErrorResponse,
        "description": "Database unavailable or statement/lock timeout",
    },
}

router = APIRouter(prefix="/v1/live/runs", tags=["live lifecycle"], responses=LIVE_ERRORS)

# Outside `/v1/live/runs` so `GET /v1/live/runs/{run_id}` cannot take the path.
whoami_router = APIRouter(prefix="/v1/live", tags=["live lifecycle"], responses=LIVE_ERRORS)


def store(request: Request) -> LiveStore:
    return LiveStore(request.app.state.store)


# Registered before `GET /{run_id}`, which would otherwise take "counts" as a run id and 422.
@router.get(
    "/counts",
    response_model=RunStateCounts,
    description="Every live run in the caller's read scope (the same scope as `GET "
    "/v1/live/runs`, including the `enterprise` filter for platform principals) counted by "
    "stored state, with the oldest and newest `created_at`. One statement, not one page: "
    "use it for all-time totals beside a newest-first page.",
)
def count_runs(request: Request, caller: Caller, enterprise: EnterpriseFilter = None):
    return store(request).state_counts(scope=read_scope(caller, enterprise))


@router.post(
    "",
    status_code=201,
    response_model=CreateResult,
    responses={**WRITE_ERRORS, 200: {"model": CreateResult}},
)
def create_run(registration: RunCreate, request: Request, response: Response, caller: Caller):
    try:
        result = store(request).create(registration, caller.write_enterprise_id())
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    response.status_code = 201 if result["created"] else 200
    return result


@router.get(
    "",
    response_model=RunPage,
    description="Runs in the caller's scope, newest first, optionally filtered. `q` matches a "
    "run id by prefix (a full id included) or the registered task id or model label by "
    "case-insensitive substring; surrounding whitespace is ignored and `%`/`_` match "
    "themselves. Repeat `state` to keep any of several recorded states. Continue with "
    "`before=<next_cursor>` and the same filters. `include_counts=true` adds `counts`: every "
    "run in the scope (`total`) and the runs matching the filters across all pages "
    "(`matched`), read in the same snapshot as the page.",
)
def list_runs(
    request: Request,
    caller: Caller,
    enterprise: EnterpriseFilter = None,
    before: int | None = Query(None, gt=0, le=MAX_CURSOR),
    limit: int = Query(50, ge=1, le=100),
    q: str | None = Query(None, max_length=MAX_RUN_SEARCH_LENGTH),
    state: Annotated[list[State] | None, Query(max_length=RUN_STATE_COUNT)] = None,
    include_counts: bool = Query(False),
):
    scope = read_scope(caller, enterprise)
    try:
        run_filter = RunFilter(search=normalized_search(q), states=frozenset(state or ()))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return store(request).list_runs(
        before, limit, scope=scope, run_filter=run_filter, include_counts=include_counts
    )


@router.get("/{run_id}", response_model=RunSnapshot, responses=MISSING_RUN)
def get_run(
    run_id: UUID,
    request: Request,
    caller: Caller,
    enterprise: EnterpriseFilter = None,
    after: int = Query(0, ge=0, le=MAX_CURSOR),
    limit: int = Query(256, ge=1, le=256),
):
    try:
        return store(request).get(run_id, after, limit, scope=read_scope(caller, enterprise))
    except MissingRunError as error:
        raise HTTPException(404, str(error)) from error


@router.get(
    "/{run_id}/policy",
    response_model=RunPolicy,
    responses=MISSING_RUN,
    description="Concurrency policy versions active while this run was open (queued or "
    "running), oldest first. Links record configuration only and are not evidence of "
    "enforcement. `versions` is empty for runs that are not coding-agent runs or that were "
    "registered before policy tracking. `operator`, `reason` and `request_id` are platform "
    "operator context: they are null for enterprise members and SDK keys and shown to "
    "platform principals.",
)
def get_run_policy(
    run_id: UUID, request: Request, caller: Caller, enterprise: EnterpriseFilter = None
):
    try:
        scope = read_scope(caller, enterprise)
        return PolicyStore(request.app.state.store).run_policy(
            run_id, scope, include_operator_detail=caller.kind in PLATFORM_KINDS
        )
    except MissingRunError as error:
        raise HTTPException(404, str(error)) from error


@router.post(
    "/{run_id}/records", response_model=BatchResult, responses={**WRITE_ERRORS, **MISSING_RUN}
)
def ingest_records(
    run_id: UUID, batch: LiveBatch, request: Request, background: BackgroundTasks, caller: Caller
):
    try:
        result = store(request).ingest(run_id, batch, caller.read_scope(None))
    except MissingRunError as error:
        raise HTTPException(404, str(error)) from error
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if holds_terminal_step_event(batch):
        # After the commit: an attribution failure must not fail the acknowledged ingest.
        background.add_task(attribute_after_ingest, request.app.state.attribution, run_id)
    return result


@router.post(
    "/{run_id}/state", response_model=ChangeResult, responses={**WRITE_ERRORS, **MISSING_RUN}
)
def change_run(
    run_id: UUID, change: RunChange, request: Request, background: BackgroundTasks, caller: Caller
):
    try:
        result = store(request).change(run_id, change, caller.read_scope(None))
    except MissingRunError as error:
        raise HTTPException(404, str(error)) from error
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    if change.state in TERMINAL_STATES:
        # A closing run gets a final audit, which flags rows whose window gained late samples;
        # if this pass fails, the next attribution read repeats it.
        background.add_task(attribute_after_ingest, request.app.state.attribution, run_id)
    return result


def holds_terminal_step_event(batch: LiveBatch) -> bool:
    """A terminal event that arrives before its predecessors and is applied by a later
    non-terminal batch triggers nothing here; the next attribution read reconciles it."""
    return any(
        isinstance(record, StepEvent) and record.state in TERMINAL_STATES
        for record in batch.records
    )


@whoami_router.get(
    "/whoami",
    response_model=WhoAmI,
    description="The identity the worker resolves for the presented credential: its kind, "
    "enterprise and, for an SDK key, the key's id, name and visible prefix. The platform "
    "service token and open mode without a credential report `platform_service` with no "
    "enterprise: runs recorded with them are unassigned. A revoked or unknown key is 401 and a "
    "key of a suspended enterprise is 403, as on every other live route. The response never "
    "carries a token or its hash.",
)
def whoami(response: Response, caller: Caller, identity: Identity):
    response.headers.update(NO_STORE)
    if caller.kind == "sdk_key":
        if caller.key_id is None:
            raise unauthenticated()
        key = identity.describe_key(caller.key_id)
        if key is None:
            raise unauthenticated()
        return WhoAmI(
            kind=caller.kind,
            enterprise=WhoAmIEnterprise(
                enterprise_id=key["enterprise_id"],
                name=key["enterprise_name"],
                status=key["enterprise_status"],
            ),
            key=WhoAmIKey(
                key_id=key["key_id"], name=key["name"], visible_prefix=key["visible_prefix"]
            ),
        )
    if caller.kind in ("member", "platform_admin"):
        if caller.user_id is None:
            raise unauthenticated()
        profile = identity.describe_user(caller.user_id)
        if profile is None:
            raise unauthenticated()
        enterprise = (
            None
            if profile["enterprise_id"] is None
            else WhoAmIEnterprise(
                enterprise_id=profile["enterprise_id"],
                name=profile["enterprise_name"],
                status=profile["enterprise_status"],
            )
        )
        return WhoAmI(kind=caller.kind, enterprise=enterprise, key=None)
    return WhoAmI(kind=caller.kind, enterprise=None, key=None)
