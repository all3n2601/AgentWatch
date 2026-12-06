import json
import logging
import os
from contextlib import asynccontextmanager
from uuid import UUID

import anyio
import psycopg
from agentwatch_attribution.rules import load_rules
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import LockNotAvailable

from agentwatch_worker.admin_analysis_api import router as admin_analysis_router
from agentwatch_worker.attribution_api import router as attribution_router
from agentwatch_worker.attribution_model import ModelService
from agentwatch_worker.attribution_store import AttributionStore
from agentwatch_worker.auth import AuthConfig, check_open_mode, require_platform
from agentwatch_worker.contracts import RunIngest, TelemetryBatch
from agentwatch_worker.identity_api import (
    admin_router,
    auth_router,
    enterprise_router,
    identity_error_response,
    rate_limited,
)
from agentwatch_worker.identity_limits import AUTH_HASH_CONCURRENCY, IDENTITY_API_PREFIXES
from agentwatch_worker.identity_store import IdentityError, IdentityStore
from agentwatch_worker.live_api import router as live_router
from agentwatch_worker.live_api import whoami_router
from agentwatch_worker.live_limits import LiveBodyLimit
from agentwatch_worker.policy_api import router as policy_router
from agentwatch_worker.run_analysis_api import router as analysis_router
from agentwatch_worker.run_analysis_cache import AnalysisCache
from agentwatch_worker.store import ConflictError, RunStore, database_url


@asynccontextmanager
async def lifespan(app):
    # Parsed before migrating: a malformed mode, override or service token stops startup
    # instead of weakening auth, and before migration 0007, which cannot be undone in place.
    auth = AuthConfig.from_environ(os.environ)
    app.state.store = RunStore(database_url(os.environ))
    app.state.store.migrate()
    app.state.identity = IdentityStore(app.state.store)
    check_open_mode(auth, app.state.identity.has_enterprises())
    app.state.auth = auth
    app.state.auth_hash_limiter = anyio.CapacityLimiter(AUTH_HASH_CONCURRENCY)
    # Rules and the model pair are read once here; a pair that cannot be served is reported
    # through the model status, never a worker that fails to start.
    app.state.attribution = AttributionStore(
        app.state.store, load_rules(), ModelService.from_environ(os.environ)
    )
    # Per process: reports are reused until their scope's runs change (ADR 0018).
    app.state.analysis_cache = AnalysisCache()
    yield


# Live and policy bodies can carry operator text or producer evidence that must not be echoed;
# identity bodies carry passwords and tokens.
LIVE_API_PREFIXES = ("/v1/live/", "/v1/policies/", *IDENTITY_API_PREFIXES)

app = FastAPI(title="AgentWatch Ingestion API", version="0.3.0", lifespan=lifespan)
app.include_router(live_router)
app.include_router(whoami_router)
app.include_router(policy_router)
app.include_router(attribution_router)
app.include_router(analysis_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(admin_analysis_router)
app.include_router(enterprise_router)
app.add_exception_handler(IdentityError, identity_error_response)
app.add_middleware(LiveBodyLimit)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    if request.url.path.startswith(LIVE_API_PREFIXES):
        # Validation input can contain nonfinite numbers or sensitive producer evidence.
        # Return actionable locations/messages without reflecting the entire supplied record.
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                    for item in error.errors()
                ]
            },
        )
    return await request_validation_exception_handler(request, error)


@app.exception_handler(psycopg.Error)
async def unavailable_storage(request, error):
    if isinstance(error, LockNotAvailable) and request.url.path.startswith(IDENTITY_API_PREFIXES):
        # A sign-in lock wait that timed out is contention on one email, like a rate limit.
        return rate_limited()
    if request.url.path.startswith(LIVE_API_PREFIXES):
        if isinstance(error, psycopg.DataError) and request.method == "POST":
            return JSONResponse(status_code=422, content={"detail": "Invalid live database value"})
        if not isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
            # PostgreSQL exception messages can contain producer values; retain only diagnostics.
            logging.getLogger(__name__).error(
                "Unexpected live storage failure: type=%s sqlstate=%s",
                type(error).__name__,
                error.sqlstate,
            )
            return JSONResponse(status_code=500, content={"detail": "Internal storage failure"})
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "worker"}


@app.get("/readyz")
def ready(request: Request):
    try:
        request.app.state.store.ready()
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ready", "storage": "postgresql"}


# Legacy non-live runs belong to no enterprise: platform principals only. The dependency runs
# before body validation, so an unauthenticated request is a 401, never a 422.
PLATFORM_ONLY = [Depends(require_platform)]


@app.post("/v1/runs", status_code=201, dependencies=PLATFORM_ONLY)
def ingest(batch: RunIngest, request: Request, response: Response):
    try:
        result = request.app.state.store.ingest(batch)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None
    response.status_code = 201 if result["created"] else 200
    return result


@app.get("/v1/runs", dependencies=PLATFORM_ONLY)
def history(
    request: Request, limit: int = Query(50, ge=1, le=100), before: int | None = Query(None, gt=0)
):
    return request.app.state.store.list_runs(limit, before)


@app.get("/v1/runs/{run_id}", dependencies=PLATFORM_ONLY)
def get_run(run_id: UUID, request: Request):
    run = request.app.state.store.get(run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


@app.post("/v1/runs/{run_id}/telemetry", dependencies=PLATFORM_ONLY)
def telemetry(run_id: UUID, batch: TelemetryBatch, request: Request):
    try:
        added = request.app.state.store.append_telemetry(run_id, batch)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except psycopg.Error:
        raise HTTPException(503, "Database unavailable") from None
    if added is None:
        raise HTTPException(404, "Run not found")
    return {"run_id": str(run_id), "added": added}


@app.get("/v1/runs/{run_id}/artifacts/{filename}", dependencies=PLATFORM_ONLY)
def artifact(run_id: UUID, filename: str, request: Request):
    if filename not in {"results.json", "spans.jsonl", "samples.jsonl"}:
        raise HTTPException(404, "Unknown artifact")
    content = request.app.state.store.artifact(run_id, filename)
    if content is None:
        raise HTTPException(404, "Run not found")
    body = (
        json.dumps(content, indent=2) + "\n"
        if filename.endswith(".json")
        else "".join(json.dumps(row) + "\n" for row in content)
    )
    return Response(
        body,
        media_type="application/json" if filename.endswith(".json") else "application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{run_id}-{filename}"'},
    )
