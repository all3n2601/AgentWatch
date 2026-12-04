"""Read-only analyses of the caller's live runs: unusually slow runs and passed/failed paths.

Both read only the caller's scope (`read_scope`: a member or SDK key gets its own enterprise
whatever `enterprise` says; a platform principal may choose an enterprise or `unassigned`), and
are reused per worker process until that scope's runs change (`run_analysis_cache`).
"""

from agentwatch_sdk.analysis import PathReport, SlowRunReport
from agentwatch_sdk.live import ErrorResponse
from fastapi import APIRouter, Query, Request

from agentwatch_worker.auth import AUTH_ERRORS, Caller, EnterpriseFilter, read_scope
from agentwatch_worker.run_analysis import (
    MIN_GROUP_RUNS,
    SLOW_RUN_MEDIAN_MULTIPLE,
    SLOW_RUN_PERCENTILE,
)
from agentwatch_worker.run_analysis_cache import CachedRunAnalyses
from agentwatch_worker.run_analysis_store import (
    MAX_ANALYSED_RUNS,
    MAX_LISTED_SLOW_RUNS,
    RunAnalysisStore,
)

# A registered task id or service id: 1 to 128 characters, not blank, no NUL (PostgreSQL text
# cannot hold one, so it is refused as a 422 rather than failing the read).
IDENTIFIER_PATTERN = r"^[^\x00]*[^\x00\s][^\x00]*$"
IDENTIFIER_LENGTH = 128

router = APIRouter(
    prefix="/v1/live/analysis",
    tags=["live run analysis"],
    responses={
        **AUTH_ERRORS,
        422: {"model": ErrorResponse, "description": "Invalid request parameters"},
        500: {"model": ErrorResponse, "description": "Unexpected internal storage failure"},
        503: {
            "model": ErrorResponse,
            "description": "Database unavailable or statement/lock timeout",
        },
    },
)


# Shared by both descriptions: when a report is recalculated, and what `computed_at` means.
REUSE_NOTE = (
    " The worker reuses a report until the scope's ended runs, their applied records or their "
    "policy links change, checked on every request; `computed_at` is the database time the "
    "report's data was read, so a reused report keeps it."
)


def analyses(request: Request) -> CachedRunAnalyses:
    return CachedRunAnalyses(
        RunAnalysisStore(request.app.state.store), request.app.state.analysis_cache
    )


@router.get(
    "/slow-runs",
    response_model=SlowRunReport,
    description="Completed and failed runs in the caller's scope that were unusually slow for "
    "their group (the same task, model server and limit setting): slower than "
    f"{SLOW_RUN_PERCENTILE:.0%} of the group's completed runs and more than "
    f"{SLOW_RUN_MEDIAN_MULTIPLE:g} times their median, in groups of at least {MIN_GROUP_RUNS} "
    "timed completed runs. Only completed runs set that baseline, so quick failures cannot lower "
    "it; cancelled runs are not read. Each run's time and "
    "its parts (waiting for a runner slot, model calls, tools, retrieval, other) are measured "
    "from its own step ticks on one clock; runs that cannot be timed are counted by reason, "
    f"never as zero. Reads the newest {MAX_ANALYSED_RUNS} completed and failed runs and lists the "
    f"{MAX_LISTED_SLOW_RUNS} with the most extra seconds. `estimated_model_queue` is an "
    "estimate from vLLM's server-wide counters, shared by overlapping runs." + REUSE_NOTE,
)
def slow_runs(request: Request, caller: Caller, enterprise: EnterpriseFilter = None):
    return analyses(request).slow_runs(read_scope(caller, enterprise))


@router.get(
    "/paths",
    response_model=PathReport,
    description="The scope's tasks with their passed (completed) and failed run counts, and for "
    "`task` the most common passed and failed step paths side by side. A path is the run's "
    "tool, retrieval and other steps in submission order (model calls left out), each named by "
    "its tool or step id, with failed steps marked. `model_server` keeps only runs whose model "
    "calls went to that server (`not recorded` for runs that name none). Tool arguments, such "
    "as which file a read opened, are not recorded. An observed difference, not a cause."
    + REUSE_NOTE,
)
def paths(
    request: Request,
    caller: Caller,
    enterprise: EnterpriseFilter = None,
    task: str | None = Query(None, max_length=IDENTIFIER_LENGTH, pattern=IDENTIFIER_PATTERN),
    model_server: str | None = Query(
        None, max_length=IDENTIFIER_LENGTH, pattern=IDENTIFIER_PATTERN
    ),
):
    return analyses(request).paths(read_scope(caller, enterprise), task, model_server)
