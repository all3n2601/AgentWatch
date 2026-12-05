"""Customer health rules (R1 to R11 and flag F) and their boundaries, without a database."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest
from agentwatch_worker import customer_health as health
from agentwatch_worker.customer_health import (
    EnterpriseFacts,
    FlaggedKey,
    RunFacts,
    WeekCounts,
    activity_of,
    judge_activity,
    judge_enterprise,
)

AS_OF = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)
STUCK = timedelta(days=health.STUCK_DAYS)
EPSILON = timedelta(microseconds=1)


def weeks(*counts: tuple[int, int, int]) -> tuple[WeekCounts, ...]:
    """(runs, finished, failed) for this week, last week, ...; missing weeks are empty."""
    padded = [*counts] + [(0, 0, 0)] * (health.USUAL_WEEKS + 1 - len(counts))
    return tuple(WeekCounts(*count) for count in padded)


def runs(*counts: tuple[int, int, int], before: int | None = None) -> RunFacts:
    window = weeks(*counts)
    total = sum(week.runs for week in window)
    earlier = total - window[0].runs if before is None else before
    return RunFacts(
        weeks=window,
        total=total,
        before_this_week=earlier,
        first_run_at=AS_OF - 3 * DAY if total else None,
        last_run_at=AS_OF - DAY if total else None,
    )


NO_RUNS = runs()


def company(**changes) -> EnterpriseFacts:
    """A company that has gone through every journey step long ago, with a working key."""
    base = EnterpriseFacts(
        status="active",
        created_at=AS_OF - 60 * DAY,
        first_invited_at=AS_OF - 59 * DAY,
        first_accepted_at=AS_OF - 58 * DAY,
        open_invites=0,
        oldest_open_invite_at=None,
        active_people=2,
        deactivated_people=0,
        signed_in_this_week=1,
        last_sign_in_at=AS_OF - DAY,
        active_keys=1,
        revoked_keys=0,
        keys_used_this_week=1,
        first_active_key_at=AS_OF - 57 * DAY,
        last_key_use_at=AS_OF - DAY,
        runs=runs((10, 10, 0), (10, 10, 0), (10, 10, 0)),
    )
    return replace(base, **changes)


def judged(**changes):
    return judge_enterprise(company(**changes), AS_OF)


def test_run_facts_need_exactly_five_weeks():
    with pytest.raises(ValueError):
        RunFacts(
            weeks=(WeekCounts(),), total=0, before_this_week=0, first_run_at=None, last_run_at=None
        )


def test_r1_suspended_wins_over_everything():
    result = judged(status="suspended", first_invited_at=None)
    assert (result.rule, result.code, result.tone) == ("R1", "suspended", "wait")


def test_r2_nobody_invited_is_stuck_only_after_two_days():
    exactly = judged(created_at=AS_OF - STUCK, first_invited_at=None, first_accepted_at=None)
    assert (exactly.rule, exactly.code, exactly.tone) == ("R2", "just_created", "wait")
    later = judged(created_at=AS_OF - STUCK - EPSILON, first_invited_at=None)
    assert (later.rule, later.code, later.tone) == ("R2", "not_started", "help")


def test_r3_open_invite_waits_two_days_then_is_stuck():
    pending = {"first_accepted_at": None, "active_people": 0, "open_invites": 1}
    waiting = judged(**pending, oldest_open_invite_at=AS_OF - STUCK)
    assert (waiting.code, waiting.tone) == ("invited_waiting", "wait")
    stuck = judged(**pending, oldest_open_invite_at=AS_OF - STUCK - EPSILON)
    assert (stuck.rule, stuck.code, stuck.tone) == ("R3", "stuck_before_sign_up", "help")


def test_r3_every_invite_expired():
    result = judged(first_accepted_at=None, open_invites=0, oldest_open_invite_at=None)
    assert (result.rule, result.code, result.tone) == ("R3", "invite_expired", "help")


def test_r4_everyone_who_joined_is_deactivated():
    result = judged(active_people=0, deactivated_people=2)
    assert (result.rule, result.code, result.tone) == ("R4", "nobody_active", "help")


def test_r5_no_working_key_after_sign_up():
    setup = {"runs": NO_RUNS, "active_keys": 0, "first_active_key_at": None, "revoked_keys": 1}
    exactly = judged(**setup, first_accepted_at=AS_OF - STUCK)
    assert (exactly.rule, exactly.code, exactly.tone) == ("R5", "setting_up_key", "wait")
    stuck = judged(**setup, first_accepted_at=AS_OF - STUCK - EPSILON)
    assert (stuck.rule, stuck.code, stuck.tone) == ("R5", "stuck_after_sign_up", "help")


def test_r6_key_but_no_run():
    exactly = judged(runs=NO_RUNS, first_active_key_at=AS_OF - STUCK)
    assert (exactly.rule, exactly.code, exactly.tone) == ("R6", "setting_up_first_run", "wait")
    stuck = judged(runs=NO_RUNS, first_active_key_at=AS_OF - STUCK - EPSILON)
    assert (stuck.rule, stuck.code, stuck.tone) == ("R6", "stuck_before_first_run", "help")


def test_runs_skip_the_key_rules_even_with_every_key_revoked():
    result = judged(active_keys=0, first_active_key_at=None, revoked_keys=1)
    assert result.rule == "R11"


def test_r7_gone_quiet_and_inactive():
    quiet = judge_activity(runs((0, 0, 0), (1, 1, 0)))
    assert (quiet.rule, quiet.code, quiet.tone) == ("R7", "gone_quiet", "help")
    inactive = judge_activity(runs((0, 0, 0), (0, 0, 0), (4, 4, 0)))
    assert (inactive.rule, inactive.code, inactive.tone) == ("R7", "inactive", "wait")


def usual(failed: int, finished: int = 100) -> tuple[int, int, int]:
    """One prior week holding the company's usual failures."""
    return (finished, finished, failed)


def test_r8_needs_both_fifteen_points_and_twice_usual():
    # Usual 5%: 20% is 15 points above and 4 times usual, so it is failing; 19% is not.
    assert judge_activity(runs((20, 20, 4), usual(5))).rule == "R8"
    assert judge_activity(runs((100, 100, 19), usual(5))).rule != "R8"
    # Usual 20%: 35% is 15 points above but under twice usual (40%), so it is not failing.
    assert judge_activity(runs((20, 20, 7), usual(20))).rule != "R8"
    assert judge_activity(runs((20, 20, 8), usual(20))).rule == "R8"


def test_r8_needs_three_finished_runs_this_week():
    assert judge_activity(runs((3, 2, 2), usual(0))).rule != "R8"
    assert judge_activity(runs((3, 3, 3), usual(0))).rule == "R8"


def test_r8_needs_five_finished_runs_of_history_or_the_usual_share_is_unknown():
    four = runs((5, 5, 5), (4, 4, 0))
    assert activity_of(four).usual_failed_share is None
    assert judge_activity(four).rule != "R8"
    five = runs((5, 5, 5), (5, 5, 0))
    assert activity_of(five).usual_failed_share == Fraction(0)
    assert judge_activity(five).rule == "R8"


def test_usual_share_pools_the_four_weeks_before_this_one_only():
    facts = runs((1, 1, 0), (2, 2, 1), (2, 2, 1), (2, 2, 0), (4, 4, 0), before=10)
    activity = activity_of(facts)
    assert activity.usual_finished_runs == 10
    assert activity.usual_failed_share == Fraction(2, 10)
    assert activity.failed_share == Fraction(0)


def test_no_finished_run_this_week_has_no_failed_share():
    activity = activity_of(runs((2, 0, 0), (5, 5, 1)))
    assert activity.failed_share is None


def test_cancelled_runs_are_not_finished():
    # 4 runs of which 1 finished: the 3 cancelled ones neither fail nor count toward R8.
    assert judge_activity(runs((4, 1, 1), usual(0))).rule != "R8"


def test_r9_activity_dropped_below_half_of_at_least_five():
    assert judge_activity(runs((2, 2, 0), (5, 5, 0))).rule == "R9"
    assert judge_activity(runs((3, 3, 0), (6, 6, 0))).rule == "R11"  # exactly half
    assert judge_activity(runs((1, 1, 0), (4, 4, 0))).rule == "R11"  # too few last week


def test_r10_new_has_no_run_before_this_week():
    result = judge_activity(runs((3, 3, 0), before=0))
    assert (result.rule, result.code, result.tone) == ("R10", "new", "watch")


def test_r10_needs_no_run_at_all_before_this_week_not_just_in_the_window():
    # Nothing in the 4 weeks before, but older history exists: not new.
    result = judge_activity(runs((3, 3, 0), before=7))
    assert result.rule == "R11"


def test_r11_healthy():
    result = judged()
    assert (result.rule, result.code, result.tone, result.flags) == ("R11", "healthy", "ok", ())


def orphan(name="ci runner"):
    return FlaggedKey(name, AS_OF - 30 * DAY, AS_OF - DAY)


def test_flag_f_turns_healthy_into_watch_with_the_key_as_reason():
    result = judged(orphaned_keys=(orphan(),), orphaned_key_count=1)
    assert (result.rule, result.code, result.tone) == ("F", "healthy_key_risk", "watch")
    assert [(flag.code, flag.key_name) for flag in result.flags] == [
        ("key_creator_deactivated", "ci runner")
    ]


def test_flags_are_kept_beside_a_watch_status():
    result = judged(runs=runs((3, 3, 0), before=0), orphaned_keys=(orphan(),), orphaned_key_count=1)
    assert (result.rule, [flag.code for flag in result.flags]) == (
        "R10",
        ["key_creator_deactivated"],
    )


def test_unused_key_flag_counts_the_keys_not_listed():
    unused = tuple(FlaggedKey(f"key {n}", AS_OF - 9 * DAY, None) for n in range(5))
    result = judged(unused_keys=unused, unused_key_count=8)
    assert result.rule == "F"
    assert len(result.flags) == 5 and result.more_flagged_keys == 3


def test_quiet_sign_in_flag_after_fourteen_days():
    quiet = timedelta(days=health.QUIET_SIGN_IN_DAYS)
    assert judged(last_sign_in_at=AS_OF - quiet).rule == "R11"
    flagged = judged(last_sign_in_at=AS_OF - quiet - EPSILON)
    assert [flag.code for flag in flagged.flags] == ["no_recent_sign_in"]
    # Never signed in: measured from the first accepted invite instead.
    never = judged(last_sign_in_at=None, first_accepted_at=AS_OF - quiet - EPSILON)
    assert never.flags[0].code == "no_recent_sign_in" and never.flags[0].since is None


def test_help_statuses_drop_the_quiet_sign_in_flag():
    result = judged(runs=runs((0, 0, 0), (3, 3, 0)), last_sign_in_at=AS_OF - 30 * DAY)
    assert (result.code, result.flags) == ("gone_quiet", ())


def test_r6_drops_the_never_used_flag_but_keeps_a_deactivated_creator():
    unused = (FlaggedKey("staging", AS_OF - 9 * DAY, None),)
    result = judged(
        runs=NO_RUNS,
        unused_keys=unused,
        unused_key_count=1,
        orphaned_keys=(orphan(),),
        orphaned_key_count=1,
    )
    assert result.code == "stuck_before_first_run"
    assert [flag.code for flag in result.flags] == ["key_creator_deactivated"]
    assert result.more_flagged_keys == 0


def test_thresholds_report_the_applied_constants():
    values = health.thresholds()
    assert values["stuck_days"] == health.STUCK_DAYS == 2
    assert values["failing_min_points_above"] == 0.15
    assert values["key_used_update_seconds"] == 300
