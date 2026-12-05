"""Customer health rules: one status per enterprise, judged on the real calendar.

Pure functions over facts read by AdminAnalysisStore, so every rule and boundary is tested
without a database. The first rule that matches sets the status (R1 to R11); key-risk flags
(F) are added beside it. Every threshold is a named constant below and is returned with the
analysis, so the page that explains the rules shows the values that were applied.

Runs record neither the person nor the SDK key that sent them, so nothing here links a run to
a person or a key. `api_keys.last_used_at` is only a key's latest use, refreshed at most once
per KEY_USED_UPDATE_SECONDS, so "used in the last 7 days" can be up to that much stale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal

from agentwatch_worker.identity_limits import KEY_USED_UPDATE_SECONDS

# A step that has not happened this long after the step before it is "stuck" (R2, R3, R5, R6).
STUCK_DAYS = 2
# A working key never used this long after it was made is a key risk (F).
UNUSED_KEY_DAYS = 7
# Nobody active signed in for this long is a key risk (F).
QUIET_SIGN_IN_DAYS = 14
# "This week" is the 7 days ending now, "last week" the 7 before; sign-ins and key use too.
WEEK_DAYS = 7
# R8: the company's usual failed share is pooled over the 4 weeks before this one ...
USUAL_WEEKS = 4
# ... and needs this many finished runs in them; with fewer it is unknown, never 0%.
USUAL_MIN_FINISHED_RUNS = 5
# R8 needs this many finished runs this week ...
FAILING_MIN_FINISHED_RUNS = 3
# ... and a failed share at least this many points above usual, and this many times usual.
FAILING_MIN_POINTS_ABOVE = Fraction(15, 100)
FAILING_MIN_TIMES_USUAL = 2
# R9: at least this many runs last week, and fewer than this share of them this week.
DROP_MIN_LAST_WEEK_RUNS = 5
DROP_BELOW_SHARE = Fraction(1, 2)
# Typical run time is the median over at most this many of the newest completed runs this week.
RUN_TIME_MAX_RUNS = 200
# Flagged keys listed per enterprise; the rest are counted.
MAX_FLAGGED_KEYS = 5

Tone = Literal["help", "watch", "ok", "wait"]
WEEK = timedelta(days=WEEK_DAYS)


def thresholds() -> dict[str, float | int]:
    """The values the rules apply, for the page that explains them."""
    return {
        "stuck_days": STUCK_DAYS,
        "unused_key_days": UNUSED_KEY_DAYS,
        "quiet_sign_in_days": QUIET_SIGN_IN_DAYS,
        "week_days": WEEK_DAYS,
        "usual_weeks": USUAL_WEEKS,
        "usual_min_finished_runs": USUAL_MIN_FINISHED_RUNS,
        "failing_min_finished_runs": FAILING_MIN_FINISHED_RUNS,
        "failing_min_points_above": float(FAILING_MIN_POINTS_ABOVE),
        "failing_min_times_usual": FAILING_MIN_TIMES_USUAL,
        "drop_min_last_week_runs": DROP_MIN_LAST_WEEK_RUNS,
        "drop_below_share": float(DROP_BELOW_SHARE),
        "run_time_max_runs": RUN_TIME_MAX_RUNS,
        "key_used_update_seconds": KEY_USED_UPDATE_SECONDS,
    }


@dataclass(frozen=True)
class WeekCounts:
    """Runs created in one 7-day window, by outcome. Finished means completed or failed."""

    runs: int = 0
    finished: int = 0
    failed: int = 0


@dataclass(frozen=True)
class RunFacts:
    """Runs of one enterprise (or of the unassigned producers) as of the analysis time."""

    # weeks[0] is this week, weeks[1] last week, up to weeks[USUAL_WEEKS].
    weeks: tuple[WeekCounts, ...]
    total: int
    before_this_week: int
    first_run_at: datetime | None
    last_run_at: datetime | None
    typical_run_seconds: float | None = None
    timed_runs: int = 0

    def __post_init__(self) -> None:
        if len(self.weeks) != USUAL_WEEKS + 1:
            raise ValueError(f"weeks must cover this week and the {USUAL_WEEKS} before it")


@dataclass(frozen=True)
class FlaggedKey:
    name: str
    created_at: datetime
    last_used_at: datetime | None


@dataclass(frozen=True)
class EnterpriseFacts:
    status: Literal["active", "suspended"]
    created_at: datetime
    first_invited_at: datetime | None
    first_accepted_at: datetime | None
    open_invites: int
    oldest_open_invite_at: datetime | None
    active_people: int
    deactivated_people: int
    signed_in_this_week: int
    # Latest sign-in of a person who is still active; None when none has signed in.
    last_sign_in_at: datetime | None
    active_keys: int
    revoked_keys: int
    keys_used_this_week: int
    first_active_key_at: datetime | None
    last_key_use_at: datetime | None
    runs: RunFacts
    # Working keys whose creator is deactivated / never used UNUSED_KEY_DAYS after creation,
    # oldest first and at most MAX_FLAGGED_KEYS of each, with the full counts beside them.
    orphaned_keys: tuple[FlaggedKey, ...] = ()
    orphaned_key_count: int = 0
    unused_keys: tuple[FlaggedKey, ...] = ()
    unused_key_count: int = 0


@dataclass(frozen=True)
class Flag:
    code: Literal["key_creator_deactivated", "key_never_used", "no_recent_sign_in"]
    key_name: str | None = None
    # The key's creation or latest use, or the latest sign-in; None when there never was one.
    since: datetime | None = None


@dataclass(frozen=True)
class Judgement:
    rule: str
    code: str
    tone: Tone
    flags: tuple[Flag, ...] = field(default_factory=tuple)
    more_flagged_keys: int = 0


@dataclass(frozen=True)
class Activity:
    """This week against last week and against the company's usual failed share."""

    this_week: WeekCounts
    last_week: WeekCounts
    # failed / finished this week; None when no run finished this week.
    failed_share: Fraction | None
    # Pooled over the USUAL_WEEKS before this one; None with fewer than USUAL_MIN_FINISHED_RUNS.
    usual_failed_share: Fraction | None
    usual_finished_runs: int


def activity_of(runs: RunFacts) -> Activity:
    this_week, last_week = runs.weeks[0], runs.weeks[1]
    prior = runs.weeks[1 : USUAL_WEEKS + 1]
    usual_finished = sum(week.finished for week in prior)
    usual_failed = sum(week.failed for week in prior)
    return Activity(
        this_week=this_week,
        last_week=last_week,
        failed_share=(
            Fraction(this_week.failed, this_week.finished) if this_week.finished else None
        ),
        usual_failed_share=(
            Fraction(usual_failed, usual_finished)
            if usual_finished >= USUAL_MIN_FINISHED_RUNS
            else None
        ),
        usual_finished_runs=usual_finished,
    )


def failing_more_than_usual(activity: Activity) -> bool:
    share, usual = activity.failed_share, activity.usual_failed_share
    return (
        activity.this_week.finished >= FAILING_MIN_FINISHED_RUNS
        and share is not None
        and usual is not None
        and share >= usual + FAILING_MIN_POINTS_ABOVE
        and share >= FAILING_MIN_TIMES_USUAL * usual
    )


def activity_dropped(activity: Activity) -> bool:
    last = activity.last_week.runs
    return last >= DROP_MIN_LAST_WEEK_RUNS and activity.this_week.runs < DROP_BELOW_SHARE * last


def judge_activity(runs: RunFacts) -> Judgement:
    """R7 to R11: the rules for a company that has runs, and for the unassigned producers."""
    activity = activity_of(runs)
    if activity.this_week.runs == 0:
        if activity.last_week.runs > 0:
            return Judgement("R7", "gone_quiet", "help")
        return Judgement("R7", "inactive", "wait")
    if failing_more_than_usual(activity):
        return Judgement("R8", "failing_more_than_usual", "help")
    if activity_dropped(activity):
        return Judgement("R9", "activity_dropped", "watch")
    if runs.before_this_week == 0:
        return Judgement("R10", "new", "watch")
    return Judgement("R11", "healthy", "ok")


def older_than(as_of: datetime, moment: datetime, days: int) -> bool:
    return as_of - moment > timedelta(days=days)


def key_flags(facts: EnterpriseFacts, as_of: datetime) -> tuple[list[Flag], int]:
    flags = [
        Flag("key_creator_deactivated", key.name, key.last_used_at) for key in facts.orphaned_keys
    ]
    flags += [Flag("key_never_used", key.name, key.created_at) for key in facts.unused_keys]
    more = (facts.orphaned_key_count - len(facts.orphaned_keys)) + (
        facts.unused_key_count - len(facts.unused_keys)
    )
    quiet_since = facts.last_sign_in_at or facts.first_accepted_at
    if (
        facts.active_people
        and facts.first_accepted_at is not None
        and quiet_since is not None
        and older_than(as_of, quiet_since, QUIET_SIGN_IN_DAYS)
    ):
        flags.append(Flag("no_recent_sign_in", None, facts.last_sign_in_at))
    return flags, more


def judge_journey(facts: EnterpriseFacts, as_of: datetime) -> Judgement:
    """R1 to R6, then the activity rules once the company has a run."""
    if facts.status == "suspended":
        return Judgement("R1", "suspended", "wait")
    if facts.first_invited_at is None:
        if older_than(as_of, facts.created_at, STUCK_DAYS):
            return Judgement("R2", "not_started", "help")
        return Judgement("R2", "just_created", "wait")
    if facts.first_accepted_at is None:
        if facts.open_invites == 0 or facts.oldest_open_invite_at is None:
            return Judgement("R3", "invite_expired", "help")
        if older_than(as_of, facts.oldest_open_invite_at, STUCK_DAYS):
            return Judgement("R3", "stuck_before_sign_up", "help")
        return Judgement("R3", "invited_waiting", "wait")
    if facts.active_people == 0:
        return Judgement("R4", "nobody_active", "help")
    if facts.runs.total == 0 and facts.active_keys == 0:
        if older_than(as_of, facts.first_accepted_at, STUCK_DAYS):
            return Judgement("R5", "stuck_after_sign_up", "help")
        return Judgement("R5", "setting_up_key", "wait")
    if facts.runs.total == 0:
        key_made = facts.first_active_key_at
        if key_made is not None and older_than(as_of, key_made, STUCK_DAYS):
            return Judgement("R6", "stuck_before_first_run", "help")
        return Judgement("R6", "setting_up_first_run", "wait")
    return judge_activity(facts.runs)


def judge_enterprise(facts: EnterpriseFacts, as_of: datetime) -> Judgement:
    """The first matching rule, with key-risk flags beside it (or as the reason, rule F)."""
    status = judge_journey(facts, as_of)
    flags, more = key_flags(facts, as_of)
    if status.tone == "help":
        # The status already asks for contact, so a quiet sign-in adds nothing; R6 already
        # says the key has not been used.
        flags = [
            flag
            for flag in flags
            if flag.code != "no_recent_sign_in"
            and not (status.rule == "R6" and flag.code == "key_never_used")
        ]
        if status.rule == "R6":
            more = facts.orphaned_key_count - len(facts.orphaned_keys)
    if status.tone == "ok" and flags:
        return Judgement("F", "healthy_key_risk", "watch", tuple(flags), more)
    return Judgement(status.rule, status.code, status.tone, tuple(flags), more if flags else 0)
