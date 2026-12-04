"""Platform-admin analyses: customer health (C1) and server load (P1), read-only.

Both routes sit under `/v1/admin`, behind the same platform-admin guard as the rest of the admin
API: enterprise members, SDK keys and the platform service token get 403, a missing or unknown
credential 401. They aggregate across every enterprise, which is why only platform admins may
read them. Responses are bounded (see admin_analysis_store) and never carry secrets.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from agentwatch_worker.admin_analysis_store import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    MIN_WINDOW_DAYS,
    AdminAnalysisStore,
)
from agentwatch_worker.auth import AUTH_ERRORS, require_admin
from agentwatch_worker.identity_api import SHARED_ERRORS

Tone = Literal["help", "watch", "ok", "wait"]
StatusCode = Literal[
    "suspended",
    "not_started",
    "just_created",
    "invite_expired",
    "stuck_before_sign_up",
    "invited_waiting",
    "nobody_active",
    "stuck_after_sign_up",
    "setting_up_key",
    "stuck_before_first_run",
    "setting_up_first_run",
    "gone_quiet",
    "inactive",
    "failing_more_than_usual",
    "activity_dropped",
    "new",
    "healthy",
    "healthy_key_risk",
]
ActivityCode = Literal[
    "gone_quiet", "inactive", "failing_more_than_usual", "activity_dropped", "new", "healthy"
]
FlagCode = Literal["key_creator_deactivated", "key_never_used", "no_recent_sign_in"]


class WeekOut(BaseModel):
    runs: int
    finished: int = Field(description="Runs that completed or failed")
    failed: int


class ActivityOut(BaseModel):
    weeks: list[WeekOut] = Field(
        description="Runs created this week (the 7 days ending at as_of) first, then each of "
        "the 4 weeks before it"
    )
    total_runs: int
    runs_before_this_week: int
    first_run_at: datetime | None
    last_run_at: datetime | None
    failed_share: float | None = Field(
        description="Failed / finished this week; null when no run finished this week"
    )
    usual_failed_share: float | None = Field(
        description="Pooled over the 4 weeks before this one; null with fewer than "
        "usual_min_finished_runs finished runs (unknown, not 0)"
    )
    usual_finished_runs: int
    typical_run_seconds: float | None = Field(
        description="Median duration of completed runs this week on each run's own monotonic "
        "clock (first step submitted to last step finished); null when none could be timed or "
        "when run_times_available is false"
    )
    timed_runs: int = Field(
        description="Runs the median covers (at most run_time_max_runs per company)"
    )


class FlagOut(BaseModel):
    code: FlagCode
    key_name: str | None
    since: datetime | None = Field(
        description="The key's latest use (deactivated creator) or creation (never used), or "
        "the latest sign-in (null when nobody active has signed in)"
    )


class JudgementOut(BaseModel):
    rule: str = Field(description="R1 to R11, or F for a healthy company with a key risk")
    code: StatusCode
    tone: Tone
    flags: list[FlagOut]
    more_flagged_keys: int


class ActivityJudgementOut(JudgementOut):
    code: ActivityCode


class JourneyOut(BaseModel):
    created_at: datetime
    first_invited_at: datetime | None
    first_accepted_at: datetime | None
    first_key_at: datetime | None
    first_run_at: datetime | None
    runs_every_week: bool = Field(description="Runs this week and last week")


class PeopleOut(BaseModel):
    active: int
    deactivated: int
    signed_in_this_week: int = Field(description="Active people with a sign-in in 7 days")
    last_sign_in_at: datetime | None


class InvitesOut(BaseModel):
    open: int
    oldest_open_at: datetime | None


class KeysOut(BaseModel):
    active: int
    revoked: int
    used_this_week: int = Field(
        description="Working keys whose latest use is within 7 days; the latest use is "
        "refreshed at most every key_used_update_seconds"
    )
    first_active_at: datetime | None
    last_used_at: datetime | None


class EnterpriseHealthOut(BaseModel):
    enterprise_id: UUID
    name: str
    slug: str
    status: Literal["active", "suspended"]
    created_at: datetime
    journey: JourneyOut
    people: PeopleOut
    invites: InvitesOut
    keys: KeysOut
    activity: ActivityOut
    judgement: JudgementOut


class UnassignedHealthOut(BaseModel):
    activity: ActivityOut
    judgement: ActivityJudgementOut


class HealthThresholdsOut(BaseModel):
    stuck_days: int
    unused_key_days: int
    quiet_sign_in_days: int
    week_days: int
    usual_weeks: int
    usual_min_finished_runs: int
    failing_min_finished_runs: int
    failing_min_points_above: float
    failing_min_times_usual: int
    drop_min_last_week_runs: int
    drop_below_share: float
    run_time_max_runs: int
    key_used_update_seconds: int


class CustomerHealthOut(BaseModel):
    as_of: datetime = Field(description="The server instant every rule and window is judged at")
    run_times_available: bool = Field(
        description="False when the typical run times could not be read in time; every "
        "typical_run_seconds is then null and unknown (not 'no run timed'), and every other "
        "figure, which no rule takes from run times, is still read"
    )
    thresholds: HealthThresholdsOut
    enterprises: list[EnterpriseHealthOut]
    unassigned: UnassignedHealthOut


class LoadWindowOut(BaseModel):
    days: int
    start: datetime = Field(description="Midnight UTC of the window's first day")


class LoadTotalsOut(BaseModel):
    records: int
    step_events: int
    resource_samples: int
    step_payload_bytes: int
    sample_payload_bytes: int
    batches: int = Field(description="Accepting transactions that stored at least one record")
    runs_with_records: int
    runs_registered: int = Field(description="Every registered live run, all time")
    first_minute: datetime | None
    last_minute: datetime | None
    active_minutes: int
    typical_minute_records: float | None = Field(
        description="Median records over minutes that received any"
    )


class LoadDayOut(BaseModel):
    day: date
    step_events: int
    resource_samples: int
    runs: int


class LoadHourOut(BaseModel):
    day: date
    hour: int
    step_events: int
    resource_samples: int


class BusyTaskOut(BaseModel):
    task_id: str | None
    runs: int
    records: int


class BusyMinuteOut(BaseModel):
    minute: datetime
    records: int
    batches: int
    runs: int
    tasks: list[BusyTaskOut]
    task_count: int


class SenderOut(BaseModel):
    enterprise_id: UUID | None = Field(description="Null for unassigned (platform) runs")
    name: str | None
    runs_registered: int
    runs_with_records: int
    records: int
    payload_bytes: int


class WeightOut(BaseModel):
    sampling_interval_seconds: float | None = Field(
        description="As declared at registration; null when the run declared none"
    )
    runs: int
    median_step_events: float
    median_resource_samples: float
    median_step_payload_bytes: float
    median_sample_payload_bytes: float


class StorageWeekOut(BaseModel):
    week_start: date = Field(description="Monday, UTC")
    records: int
    payload_bytes: int


class ProjectionOut(BaseModel):
    method: Literal["repeats_recent_weekly_pace"]
    pace_weeks: int
    pace_from: date
    horizon_weeks: int
    low_weekly_bytes: int
    typical_weekly_bytes: float
    high_weekly_bytes: int


class StorageOut(BaseModel):
    payload_bytes: int = Field(description="All-time sum of pg_column_size(payload)")
    earlier_payload_bytes: int = Field(description="Payload of weeks older than `weeks`")
    weeks: list[StorageWeekOut]
    projection: ProjectionOut | None = Field(
        description="An estimate, not a reading; null without a complete week of history"
    )
    records_table_bytes: int
    records_heap_bytes: int
    records_index_bytes: int
    minutes_table_bytes: int


class ServerLoadOut(BaseModel):
    as_of: datetime
    window: LoadWindowOut
    totals: LoadTotalsOut
    days: list[LoadDayOut]
    hours: list[LoadHourOut]
    busiest_minutes: list[BusyMinuteOut]
    senders: list[SenderOut]
    weight: list[WeightOut]
    storage: StorageOut


router = APIRouter(
    prefix="/v1/admin/analysis",
    tags=["platform admin"],
    dependencies=[Depends(require_admin)],
    responses={**AUTH_ERRORS, **SHARED_ERRORS},
)


def analysis_store(request: Request) -> AdminAnalysisStore:
    return AdminAnalysisStore(request.app.state.store)


Analysis = Annotated[AdminAnalysisStore, Depends(analysis_store)]


@router.get("/customer-health", response_model=CustomerHealthOut)
def customer_health(analysis: Analysis):
    """One status per enterprise from explicit rules, plus the unassigned producers' activity."""
    return analysis.customer_health()


@router.get("/server-load", response_model=ServerLoadOut)
def server_load(
    analysis: Analysis,
    days: Annotated[
        int,
        Query(
            ge=MIN_WINDOW_DAYS,
            le=MAX_WINDOW_DAYS,
            description="Whole UTC days ending today; storage figures are always all-time",
        ),
    ] = DEFAULT_WINDOW_DAYS,
):
    """Records the server stored, by time, sender and type, from live_record_minutes."""
    return analysis.server_load(days)
