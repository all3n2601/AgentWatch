import type { Route } from "next";
import type {
  CustomerHealth,
  EnterpriseHealth,
  HealthActivity,
  HealthFlag,
  HealthJudgement,
  HealthThresholds,
  HealthTone,
  StatusCode,
} from "./admin-analysis-schema";
import {
  durationWords,
  formatCount,
  gapWords,
  instantLabel,
  percentWords,
  plural,
  secondsWords,
} from "./analysis-format";
import { MISSING_VALUE } from "./measurement-format";
import { routes } from "./routes";
import type { Tone } from "./tone";

// What the Customer health page says about each company. The worker decides the status by its
// rules (services/worker/src/agentwatch_worker/customer_health.py); this module turns the
// status and the facts beside it into sentences, journey steps and activity figures. Runs
// record neither the person nor the key that sent them, so no sentence links a run to either.

/** Status colours are fixed across the admin analyses (docs/design-system.md). */
export const HEALTH_TONE: Record<HealthTone, Tone> = {
  help: "danger",
  watch: "warning",
  ok: "success",
  wait: "info",
};
export const HEALTH_TONE_LABEL: Record<HealthTone, string> = {
  help: "Needs help now",
  watch: "Watch: something changed",
  ok: "Healthy",
  wait: "Nothing to do yet, or inactive",
};
const TONE_RANK: Record<HealthTone, number> = {
  help: 0,
  watch: 1,
  ok: 2,
  wait: 3,
};

export const STATUS_LABEL: Record<StatusCode, string> = {
  suspended: "Suspended",
  not_started: "Not started",
  just_created: "Just created",
  invite_expired: "Invite expired",
  stuck_before_sign_up: "Stuck before sign-up",
  invited_waiting: "Invited, waiting",
  nobody_active: "Nobody active",
  stuck_after_sign_up: "Stuck after sign-up",
  setting_up_key: "Setting up",
  stuck_before_first_run: "Stuck before first run",
  setting_up_first_run: "Setting up",
  gone_quiet: "Gone quiet",
  inactive: "Inactive",
  failing_more_than_usual: "Failing more than usual",
  activity_dropped: "Activity dropped",
  new: "New",
  healthy: "Healthy",
  healthy_key_risk: "Healthy, key risk",
};

/** Statuses of a company that has not yet reached a first run and is overdue. */
const STUCK_CODES: ReadonlySet<StatusCode> = new Set([
  "not_started",
  "invite_expired",
  "stuck_before_sign_up",
  "nobody_active",
  "stuck_after_sign_up",
  "stuck_before_first_run",
]);

export type Advice = { why: string; action: string };

export type JourneyStep = {
  id: (typeof JOURNEY_STEPS)[number]["id"];
  label: string;
  shortLabel: string;
  reached: boolean;
  /** When the step happened; null for "runs every week", which has no single date. */
  at: string | null;
  /** Time since the step before, when both happened. */
  gap: string | null;
  /** One full sentence for assistive technology and the keyboard readout. */
  description: string;
};

export type ActivityView = {
  runsThisWeek: number;
  runsLastWeek: number;
  runsText: string;
  failedShare: number | null;
  usualFailedShare: number | null;
  failedText: string;
  usualText: string;
  runTimeText: string;
  runTimeNote: string | null;
  description: string;
};

export type HealthRow = {
  id: string;
  name: string;
  href: Route;
  tone: HealthTone;
  rule: string;
  code: StatusCode;
  status: string;
  advice: Advice;
  /** Key risks beside the status (the first one is the reason itself under rule F). */
  alsoAdvice: Advice[];
  journey: JourneyStep[];
  /** Index of the step the company is at now: the last one reached. */
  journeyPosition: number;
  activity: ActivityView;
  people: string;
  keys: string;
  /** Has keys or runs, so its activity is worth a row. */
  active: boolean;
};

export type UnassignedRow = {
  tone: HealthTone;
  rule: string;
  code: StatusCode;
  status: string;
  advice: Advice;
  activity: ActivityView;
};

export type FunnelStep = {
  label: string;
  reached: number;
  /** Median time from the step before, over companies that reached both. */
  typicalGap: string | null;
  names: string[];
};

export type HealthView = {
  asOf: string;
  rows: HealthRow[];
  unassigned: UnassignedRow;
  funnel: FunnelStep[];
  answer: string;
  activityAnswer: string;
  journeyAnswer: string;
  rules: RuleText[];
  counts: Record<HealthTone, number>;
  /** How often a key's `last_used_at` is refreshed at most, as the worker reported it. */
  keyUseRefreshSeconds: number;
};

export const JOURNEY_STEPS = [
  { id: "created", label: "Company created", shortLabel: "Made" },
  { id: "invited", label: "Person invited", shortLabel: "Invited" },
  { id: "accepted", label: "Invite accepted", shortLabel: "Joined" },
  { id: "key", label: "SDK key made", shortLabel: "Key" },
  { id: "first_run", label: "First run", shortLabel: "1st run" },
  { id: "weekly", label: "Runs every week", shortLabel: "Weekly" },
] as const;

const since = (asOf: string, at: string) =>
  durationWords(Date.parse(asOf) - Date.parse(at));

function median(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2
    ? sorted[middle]
    : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** "75% (3 of 4)", or the dash when no run finished this week. */
function failedWords(activity: HealthActivity): string {
  const week = activity.weeks[0];
  if (activity.failed_share === null) return MISSING_VALUE;
  return `${percentWords(activity.failed_share)} (${formatCount(week.failed)} of ${formatCount(week.finished)})`;
}

function usualWords(
  activity: HealthActivity,
  thresholds: HealthThresholds,
): string {
  return activity.usual_failed_share === null
    ? `${MISSING_VALUE} (fewer than ${thresholds.usual_min_finished_runs} finished runs in the ${thresholds.usual_weeks} weeks before)`
    : percentWords(activity.usual_failed_share);
}

const RUN_TIME_UNAVAILABLE = "Unavailable";
const RUN_TIME_UNAVAILABLE_NOTE = "could not be read in time";

/**
 * `runTimesAvailable` is false when the worker could not read run times in time: the run time
 * is then unknown and says so, never "not measured", which means no completed run was timed.
 */
export function activityView(
  activity: HealthActivity,
  thresholds: HealthThresholds,
  subject: string,
  runTimesAvailable = true,
): ActivityView {
  const [thisWeek, lastWeek] = activity.weeks;
  const failedText = failedWords(activity);
  const usualText = usualWords(activity, thresholds);
  const runTimeText = runTimesAvailable
    ? secondsWords(activity.typical_run_seconds)
    : RUN_TIME_UNAVAILABLE;
  const runTimeSentence = !runTimesAvailable
    ? RUN_TIME_UNAVAILABLE_NOTE
    : activity.typical_run_seconds === null
      ? "not measured"
      : runTimeText;
  const runTimeNote = !runTimesAvailable
    ? RUN_TIME_UNAVAILABLE_NOTE
    : activity.typical_run_seconds === null
      ? null
      : activity.timed_runs >= thresholds.run_time_max_runs
        ? `median of the newest ${formatCount(activity.timed_runs)} completed runs`
        : `median of ${plural(activity.timed_runs, "completed run")}`;
  const failedSentence =
    activity.failed_share === null
      ? "No run finished this week."
      : `${percentWords(activity.failed_share)} of this week's finished runs failed (${formatCount(thisWeek.failed)} of ${formatCount(thisWeek.finished)}); usually ${activity.usual_failed_share === null ? "unknown, too little history" : percentWords(activity.usual_failed_share)}.`;
  return {
    runsThisWeek: thisWeek.runs,
    runsLastWeek: lastWeek.runs,
    runsText: `${formatCount(thisWeek.runs)} this week, ${formatCount(lastWeek.runs)} last week`,
    failedShare: activity.failed_share,
    usualFailedShare: activity.usual_failed_share,
    failedText,
    usualText,
    runTimeText,
    runTimeNote,
    description: `${subject} sent ${plural(thisWeek.runs, "run")} this week and ${plural(lastWeek.runs, "run")} last week. ${failedSentence} Typical run time this week: ${runTimeSentence}.`,
  };
}

function activityAdvice(
  code: StatusCode,
  activity: HealthActivity,
  asOf: string,
  createdAt: string | null,
): Advice {
  const [thisWeek, lastWeek] = activity.weeks;
  switch (code) {
    case "gone_quiet":
      return {
        why: `${plural(lastWeek.runs, "run")} last week, none this week.`,
        action: "Check in: did something break on their side?",
      };
    case "inactive":
      return {
        why:
          activity.last_run_at === null
            ? "No runs recorded."
            : `No run in the last 2 weeks; the last one was ${since(asOf, activity.last_run_at)} ago.`,
        action: "Ask whether they still need the account.",
      };
    case "failing_more_than_usual":
      return {
        why: `${percentWords(activity.failed_share)} of this week's finished runs failed (${formatCount(thisWeek.failed)} of ${formatCount(thisWeek.finished)}); usually ${percentWords(activity.usual_failed_share)}.`,
        action: "Look at this week's failed runs with them.",
      };
    case "activity_dropped":
      return {
        why: `${plural(thisWeek.runs, "run")} this week against ${formatCount(lastWeek.runs)} last week.`,
        action: "Check in with them.",
      };
    case "new": {
      const after =
        createdAt && activity.first_run_at
          ? `, ${gapWords(createdAt, activity.first_run_at)} after the company was created`
          : "";
      return {
        why: `First run ${activity.first_run_at ? `${since(asOf, activity.first_run_at)} ago` : "this week"}${after}; ${plural(thisWeek.runs, "run")} so far.`,
        action: "Check their first runs look right.",
      };
    }
    default:
      return {
        why: `${plural(thisWeek.runs, "run")} this week (${formatCount(lastWeek.runs)} last week); ${percentWords(activity.failed_share)} failed, usually ${percentWords(activity.usual_failed_share)}.`,
        action: "No action.",
      };
  }
}

export function flagAdvice(flag: HealthFlag, asOf: string): Advice {
  const name = `“${flag.key_name ?? "unnamed"}”`;
  switch (flag.code) {
    case "key_creator_deactivated":
      return {
        why: `Key ${name} was made by a person who is now deactivated, and it still works${flag.since ? ` (last used ${since(asOf, flag.since)} ago)` : "; it has never been used"}.`,
        action: `Ask them to replace ${name} and revoke it.`,
      };
    case "key_never_used":
      return {
        why: `Key ${name} has never been used since it was made ${flag.since ? `${since(asOf, flag.since)} ago` : "over a week ago"}.`,
        action: `Revoke ${name} if nobody needs it.`,
      };
    case "no_recent_sign_in":
      return {
        why: flag.since
          ? `Nobody active has signed in for ${since(asOf, flag.since)}.`
          : "Nobody active has signed in since joining.",
        action: "Check the account is still wanted.",
      };
  }
}

function journeyAdvice(
  row: EnterpriseHealth,
  thresholds: HealthThresholds,
  asOf: string,
): Advice | null {
  const { journey, invites, keys } = row;
  switch (row.judgement.code) {
    case "suspended":
      return {
        why: "The company is suspended, so its people and SDK keys are refused.",
        action:
          "Check the audit log for why; reactivate it once that is resolved.",
      };
    case "not_started":
      return {
        why: `Created ${since(asOf, journey.created_at)} ago and nobody has been invited.`,
        action: "Invite the company's first person.",
      };
    case "just_created":
      return {
        why: `Created ${since(asOf, journey.created_at)} ago.`,
        action: "Invite the company's first person.",
      };
    case "invite_expired":
      return {
        why: "Every invite expired before anyone accepted it.",
        action: "Send a new invite.",
      };
    case "stuck_before_sign_up":
    case "invited_waiting": {
      const sent = invites.oldest_open_at ?? journey.first_invited_at;
      const ago = sent ? `${since(asOf, sent)} ago` : "earlier";
      return row.judgement.code === "stuck_before_sign_up"
        ? {
            why: `Invited ${ago}; nobody has accepted.`,
            action: "Resend the invite and confirm the email address.",
          }
        : {
            why: `Invite sent ${ago}; still inside the usual ${plural(thresholds.stuck_days, "day")}.`,
            action: "None yet.",
          };
    }
    case "nobody_active":
      return {
        why: "Everyone who joined is deactivated.",
        action: "Invite a new person for them.",
      };
    case "stuck_after_sign_up":
    case "setting_up_key": {
      const joined = journey.first_accepted_at
        ? `${since(asOf, journey.first_accepted_at)} ago`
        : "earlier";
      const revoked = keys.revoked
        ? ` (${plural(keys.revoked, "key")} revoked)`
        : "";
      return row.judgement.code === "stuck_after_sign_up"
        ? {
            why: `Joined ${joined}; no working SDK key yet${revoked}.`,
            action:
              "Send the SDK setup guide: Settings, SDK keys, then the record-a-run example.",
          }
        : { why: `Joined ${joined}.`, action: "None yet." };
    }
    case "stuck_before_first_run":
    case "setting_up_first_run": {
      const made = keys.first_active_at
        ? `${since(asOf, keys.first_active_at)} ago`
        : "earlier";
      if (row.judgement.code === "setting_up_first_run")
        return { why: `SDK key made ${made}.`, action: "None yet." };
      return keys.last_used_at
        ? {
            why: `SDK key made ${made} and no run has arrived, although a key was used ${since(asOf, keys.last_used_at)} ago, so their SDK calls may be failing.`,
            action: "Look at their SDK errors with them.",
          }
        : {
            why: `SDK key made ${made}, never used, and no run has arrived.`,
            action:
              "Walk them through their first run with the record-a-run example.",
          };
    }
    default:
      return null;
  }
}

function adviceFor(
  judgement: HealthJudgement,
  activity: HealthActivity,
  asOf: string,
  createdAt: string | null,
  journey: Advice | null,
): { advice: Advice; also: Advice[] } {
  const flags = judgement.flags.map((flag) => flagAdvice(flag, asOf));
  if (judgement.more_flagged_keys > 0)
    flags.push({
      why: `${plural(judgement.more_flagged_keys, "more key")} with a risk.`,
      action: "Open the company's keys to review them.",
    });
  if (judgement.code === "healthy_key_risk" && flags.length > 0)
    return { advice: flags[0], also: flags.slice(1) };
  return {
    advice:
      journey ?? activityAdvice(judgement.code, activity, asOf, createdAt),
    also: flags,
  };
}

function journeyOf(row: EnterpriseHealth, asOf: string): JourneyStep[] {
  const { journey } = row;
  const dates = [
    journey.created_at,
    journey.first_invited_at,
    journey.first_accepted_at,
    journey.first_key_at,
    journey.first_run_at,
  ];
  return JOURNEY_STEPS.map((step, index) => {
    if (step.id === "weekly") {
      const [thisWeek, lastWeek] = row.activity.weeks;
      return {
        ...step,
        reached: journey.runs_every_week,
        at: null,
        gap: null,
        description: journey.runs_every_week
          ? `${row.name} ran this week and last week (${plural(thisWeek.runs, "run")} and ${plural(lastWeek.runs, "run")}).`
          : `${row.name} has not run in both this week and last week.`,
      };
    }
    const at = dates[index];
    const previous = index > 0 ? dates[index - 1] : null;
    const gap = index > 0 ? gapWords(previous, at) : null;
    return {
      ...step,
      reached: at !== null,
      at,
      gap,
      description:
        at === null
          ? `${row.name} has not reached “${step.label}” yet.`
          : `${row.name}: ${step.label} on ${instantLabel(at)}, ${since(asOf, at)} ago${gap ? `, ${gap} after the step before` : ""}.`,
    };
  });
}

function peopleWords(row: EnterpriseHealth): string {
  return `${formatCount(row.people.signed_in_this_week)} of ${formatCount(row.people.active)} active`;
}

function keysWords(row: EnterpriseHealth): string {
  return `${formatCount(row.keys.used_this_week)} of ${plural(row.keys.active, "working key")}`;
}

export function healthRow(
  row: EnterpriseHealth,
  thresholds: HealthThresholds,
  asOf: string,
  runTimesAvailable = true,
): HealthRow {
  const journey = journeyOf(row, asOf);
  const firstMissing = journey.findIndex((step) => !step.reached);
  const { advice, also } = adviceFor(
    row.judgement,
    row.activity,
    asOf,
    row.created_at,
    journeyAdvice(row, thresholds, asOf),
  );
  return {
    id: row.enterprise_id,
    name: row.name,
    href: routes.adminEnterprise(row.enterprise_id),
    tone: row.judgement.tone,
    rule: row.judgement.rule,
    code: row.judgement.code,
    status: STATUS_LABEL[row.judgement.code],
    advice,
    alsoAdvice: also,
    journey,
    journeyPosition:
      firstMissing === -1 ? journey.length - 1 : Math.max(0, firstMissing - 1),
    activity: activityView(
      row.activity,
      thresholds,
      row.name,
      runTimesAvailable,
    ),
    people: peopleWords(row),
    keys: keysWords(row),
    active: row.activity.total_runs > 0 || row.keys.active > 0,
  };
}

function funnelOf(rows: readonly HealthRow[]): FunnelStep[] {
  return JOURNEY_STEPS.map((step, index) => {
    const reached = rows.filter((row) => row.journey[index].reached);
    const gaps = reached
      .map((row) => {
        const from = index > 0 ? row.journey[index - 1].at : null;
        const to = row.journey[index].at;
        return from && to ? Date.parse(to) - Date.parse(from) : null;
      })
      .filter((gap): gap is number => gap !== null);
    const typical = median(gaps);
    return {
      label: step.label,
      reached: reached.length,
      typicalGap: typical === null ? null : durationWords(typical),
      names: reached.map((row) => row.name),
    };
  });
}

/** The unassigned producers' status as a sentence, when it is worth acting on. */
function unassignedWords(judgement: HealthJudgement): string {
  return judgement.tone === "help" || judgement.tone === "watch"
    ? ` Runs with no company, from the platform's own producers, are marked “${STATUS_LABEL[judgement.code]}”.`
    : "";
}

function answerOf(
  rows: readonly HealthRow[],
  counts: HealthView["counts"],
  unassigned: HealthJudgement,
) {
  const total = rows.length;
  if (total === 0)
    return `No companies have been created yet.${unassignedWords(unassigned)}`;
  const help = counts.help;
  const parts: string[] = [];
  const stuck = rows.filter((row) => STUCK_CODES.has(row.code)).length;
  if (stuck)
    parts.push(
      `${formatCount(stuck)} ${stuck === 1 ? "is" : "are"} stuck before a first run`,
    );
  const failing = rows.filter((row) => row.code === "failing_more_than_usual");
  if (failing.length)
    parts.push(
      `${failing.length === 1 ? `${failing[0].name} is` : `${formatCount(failing.length)} are`} failing more than usual`,
    );
  const quiet = rows.filter((row) => row.code === "gone_quiet").length;
  if (quiet)
    parts.push(
      `${formatCount(quiet)} ${quiet === 1 ? "has" : "have"} gone quiet`,
    );
  const weekly = rows.filter((row) => row.journey[5].reached).length;
  const lead = `${formatCount(help)} of ${plural(total, "company", "companies")} ${help === 1 ? "needs" : "need"} help now`;
  return `${lead}${parts.length ? `: ${parts.join(", and ")}` : ""}; ${formatCount(weekly)} of ${formatCount(total)} run every week.${unassignedWords(unassigned)}`;
}

export type RuleText = {
  id: string;
  tone: HealthTone;
  name: string;
  text: string;
};

/** The rules exactly as the worker applies them, with the thresholds it returned. */
export function rulesText(thresholds: HealthThresholds): RuleText[] {
  const days = (value: number) => plural(value, "day");
  const points = Math.round(thresholds.failing_min_points_above * 100);
  return [
    {
      id: "R1",
      tone: "wait",
      name: "Suspended",
      text: "The company's status is suspended.",
    },
    {
      id: "R2",
      tone: "help",
      name: "Not started",
      text: `Nobody invited ${days(thresholds.stuck_days)} after the company was created (before that: Just created, grey).`,
    },
    {
      id: "R3",
      tone: "help",
      name: "Stuck before sign-up, or invite expired",
      text: `An invite has been open for over ${days(thresholds.stuck_days)} without being accepted, or every invite expired. Invites last 7 days.`,
    },
    {
      id: "R4",
      tone: "help",
      name: "Nobody active",
      text: "People joined, but all of them are deactivated.",
    },
    {
      id: "R5",
      tone: "help",
      name: "Stuck after sign-up",
      text: `An invite was accepted over ${days(thresholds.stuck_days)} ago and there is no working SDK key and no run.`,
    },
    {
      id: "R6",
      tone: "help",
      name: "Stuck before first run",
      text: `A working SDK key has existed for over ${days(thresholds.stuck_days)} and no run has arrived.`,
    },
    {
      id: "R7",
      tone: "help",
      name: "Gone quiet",
      text: `Runs last week and none this week. No runs in either week: Inactive, grey. A week is the ${days(thresholds.week_days)} ending now.`,
    },
    {
      id: "R8",
      tone: "help",
      name: "Failing more than usual",
      text: `At least ${plural(thresholds.failing_min_finished_runs, "finished run")} this week, and the failed share is at least ${points} percentage points above and ${thresholds.failing_min_times_usual} times the company's own share over the ${thresholds.usual_weeks} weeks before. That usual share needs ${plural(thresholds.usual_min_finished_runs, "finished run")}; with fewer it is unknown, so this rule cannot apply. Finished means completed or failed.`,
    },
    {
      id: "R9",
      tone: "watch",
      name: "Activity dropped",
      text: `At least ${plural(thresholds.drop_min_last_week_runs, "run")} last week and fewer than ${percentWords(thresholds.drop_below_share)} as many this week.`,
    },
    {
      id: "R10",
      tone: "watch",
      name: "New",
      text: "Runs this week and none ever before.",
    },
    {
      id: "R11",
      tone: "ok",
      name: "Healthy",
      text: "Runs this week and none of the rules above apply.",
    },
    {
      id: "F",
      tone: "watch",
      name: "Key risk, shown beside any status",
      text: `A working key whose creator is deactivated; a working key never used ${days(thresholds.unused_key_days)} after it was made; or nobody active signed in for ${days(thresholds.quiet_sign_in_days)}. A Healthy company with a key risk becomes “Healthy, key risk”. Statuses that need help already ask you to contact the company, so they do not repeat the sign-in risk.`,
    },
  ];
}

export function healthView(health: CustomerHealth): HealthView {
  const {
    as_of: asOf,
    thresholds,
    run_times_available: runTimesAvailable,
  } = health;
  const rows = health.enterprises
    .map((row) => healthRow(row, thresholds, asOf, runTimesAvailable))
    .sort(
      (a, b) =>
        TONE_RANK[a.tone] - TONE_RANK[b.tone] ||
        a.name.localeCompare(b.name, "en", { sensitivity: "base" }),
    );
  const counts = { help: 0, watch: 0, ok: 0, wait: 0 };
  for (const row of rows) counts[row.tone] += 1;
  const { judgement, activity } = health.unassigned;
  const unassignedAdvice = activityAdvice(judgement.code, activity, asOf, null);
  const active = rows.filter((row) => row.active);
  const weekRuns = active.reduce(
    (sum, row) => sum + row.activity.runsThisWeek,
    0,
  );
  const funnel = funnelOf(rows);
  const firstRun = funnel[4];
  return {
    asOf,
    rows,
    unassigned: {
      tone: judgement.tone,
      rule: judgement.rule,
      code: judgement.code,
      status: STATUS_LABEL[judgement.code],
      advice: unassignedAdvice,
      activity: activityView(
        activity,
        thresholds,
        "The unassigned platform producers",
        runTimesAvailable,
      ),
    },
    funnel,
    answer: answerOf(rows, counts, judgement),
    activityAnswer:
      active.length === 0
        ? "No company has an SDK key or a run yet."
        : `${plural(active.length, "company", "companies")} with keys or runs sent ${plural(weekRuns, "run")} this week; the unassigned platform producers sent ${formatCount(activity.weeks[0].runs)}.${runTimesAvailable ? "" : " Typical run times could not be read in time, so they show as Unavailable; every other figure was read."}`,
    journeyAnswer:
      rows.length === 0
        ? "No companies have been created yet."
        : `${formatCount(firstRun.reached)} of ${plural(rows.length, "company", "companies")} have reached a first run${firstRun.typicalGap ? `, typically ${firstRun.typicalGap} after their SDK key was made` : ""}.`,
    rules: rulesText(thresholds),
    counts,
    keyUseRefreshSeconds: thresholds.key_used_update_seconds,
  };
}
