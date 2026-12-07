import Link from "next/link";
import {
  Building2,
  KeyRound,
  Mail,
  Play,
  Repeat,
  UserCheck,
} from "lucide-react";
import * as React from "react";
import { StatusBadge, TONE_DOT, TONE_TEXT } from "@/components/ui/status-badge";
import { formatCount, percentWords } from "@/lib/analysis-format";
import {
  HEALTH_TONE,
  HEALTH_TONE_LABEL,
  type ActivityView,
  type Advice,
  type HealthRow,
  type HealthView,
  type UnassignedRow,
} from "@/lib/customer-health-view";
import { HEALTH_TONES } from "@/lib/admin-analysis-schema";
import { cn } from "@/lib/utils";
import { AnalysisPanel, ColorKey, StackTableRegion } from "./analysis-parts";

// The four Customer health views. Status colours keep one meaning (HEALTH_TONE): red needs
// help now, amber is worth watching, green is healthy and grey has nothing to do yet. Colour is
// never alone: every status is also named in text.

export function HealthKey() {
  return (
    <ColorKey
      label="Status colours"
      items={HEALTH_TONES.map((tone) => ({
        id: tone,
        label: HEALTH_TONE_LABEL[tone],
        swatch: (
          <i
            aria-hidden
            className={cn(
              "inline-block size-2.5 rounded-full",
              TONE_DOT[HEALTH_TONE[tone]],
            )}
          />
        ),
      }))}
    />
  );
}

function Status({
  tone,
  status,
  rule,
}: {
  tone: HealthRow["tone"];
  status: string;
  rule: string;
}) {
  return (
    <div className="flex flex-col items-start gap-1">
      <StatusBadge label={status} tone={HEALTH_TONE[tone]} />
      <span className="text-[12px] text-ink-muted">rule {rule}</span>
    </div>
  );
}

function AlsoAdvice({ items }: { items: readonly Advice[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="mt-1.5 space-y-1 text-[12px] text-warning">
      {items.map((item) => (
        <li key={item.why}>Also: {item.why}</li>
      ))}
    </ul>
  );
}

function AlsoActions({ items }: { items: readonly Advice[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="mt-1.5 space-y-1 text-[12px] font-normal text-warning">
      {items.map((item) => (
        <li key={item.why}>{item.action}</li>
      ))}
    </ul>
  );
}

/** One row per company, worst first, with the rule that decided its status. */
export function StatusTable({
  view,
  fill = false,
}: {
  view: HealthView;
  fill?: boolean;
}) {
  return (
    <AnalysisPanel
      fill={fill}
      id="health-status"
      title="Who needs help"
      description="One row per company, worst first, with the rule that decided its status."
      actions={<HealthKey />}
      howToRead="read the status, then the reason, then do the action on the right. Rule numbers point to the list under “Why this status?”."
    >
      <StackTableRegion label="Status table">
        <table className="aw-stack-table w-full text-left text-[13px]">
          <caption className="sr-only">
            Companies by status, worst first. {view.answer}
          </caption>
          <thead>
            <tr>
              <th scope="col">Company</th>
              <th scope="col">Status</th>
              <th scope="col">Why</th>
              <th scope="col">Suggested next action</th>
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr key={row.id}>
                <th scope="row" data-label="Company">
                  <Link
                    href={row.href}
                    className="font-semibold text-ink underline-offset-2 hover:underline"
                  >
                    {row.name}
                  </Link>
                </th>
                <td data-label="Status">
                  <Status tone={row.tone} status={row.status} rule={row.rule} />
                </td>
                <td data-label="Why">
                  {row.advice.why}
                  <AlsoAdvice items={row.alsoAdvice} />
                </td>
                <td data-label="Next action" className="font-semibold">
                  {row.advice.action}
                  <AlsoActions items={row.alsoAdvice} />
                </td>
              </tr>
            ))}
            <tr>
              <th scope="row" data-label="Company">
                <span className="font-semibold">
                  Unassigned (platform producers)
                </span>
                <span className="block text-[12px] font-normal text-ink-muted">
                  runs with no company; judged by the same activity rules
                </span>
              </th>
              <td data-label="Status">
                <Status
                  tone={view.unassigned.tone}
                  status={view.unassigned.status}
                  rule={view.unassigned.rule}
                />
              </td>
              <td data-label="Why">{view.unassigned.advice.why}</td>
              <td data-label="Next action" className="font-semibold">
                {view.unassigned.advice.action}
              </td>
            </tr>
          </tbody>
        </table>
      </StackTableRegion>
    </AnalysisPanel>
  );
}

const FUNNEL_ICONS = [Building2, Mail, UserCheck, KeyRound, Play, Repeat];

/** The icon of the funnel's step by its place; decoration, the step's name is written beside it. */
function FunnelIcon({
  index,
  className,
}: {
  index: number;
  className?: string;
}) {
  const Icon = FUNNEL_ICONS[index] ?? Building2;
  return <Icon className={className} aria-hidden />;
}

function Funnel({ view, fill }: { view: HealthView; fill: boolean }) {
  const total = view.rows.length;
  return (
    <AnalysisPanel
      fill={fill}
      id="health-funnel"
      title="Adoption funnel"
      description="How many companies have reached each step, and how long the step usually took."
      howToRead="each bar is the number of companies that got this far. A big drop between two bars is where companies get stuck."
    >
      <ol className="space-y-3">
        {view.funnel.map((step, index) => {
          const share = total > 0 ? step.reached / total : 0;
          return (
            <li
              key={step.label}
              className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_auto] items-center gap-3 text-[13px]"
            >
              <div className="flex items-start gap-2">
                <FunnelIcon
                  index={index}
                  className="mt-0.5 size-4 shrink-0 text-brand-ink"
                />
                <div>
                  <p className="font-semibold text-ink">{step.label}</p>
                  <p className="text-[12px] text-ink-muted">
                    {index === 0
                      ? "every company starts here"
                      : index === view.funnel.length - 1
                        ? "ran this week and last week"
                        : step.typicalGap
                          ? `typically ${step.typicalGap} after the step before`
                          : "no company has reached it yet"}
                  </p>
                </div>
              </div>
              <div aria-hidden className="h-3 rounded-full bg-bar-track">
                <div
                  className="h-3 rounded-full bg-series-volume"
                  style={{ width: `${share * 100}%` }}
                />
              </div>
              <p className="font-semibold text-ink tabular-nums">
                {formatCount(step.reached)} of {formatCount(total)}
                <span className="sr-only"> companies</span>
              </p>
            </li>
          );
        })}
      </ol>
    </AnalysisPanel>
  );
}

function JourneyStrip({ row }: { row: HealthRow }) {
  const toneText = TONE_TEXT[HEALTH_TONE[row.tone]];
  return (
    <li className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Link
          href={row.href}
          className="text-[13px] font-semibold text-ink underline-offset-2 hover:underline"
        >
          {row.name}
        </Link>
        <StatusBadge label={row.status} tone={HEALTH_TONE[row.tone]} />
      </div>
      <ol className="grid grid-cols-6" aria-label={`${row.name}'s journey`}>
        {row.journey.map((step, index) => {
          const current = index === row.journeyPosition;
          return (
            <li
              key={step.id}
              className="relative flex flex-col items-center text-center"
            >
              <span
                aria-hidden
                className="h-4 text-[11px] text-ink-muted tabular-nums"
              >
                {step.gap ?? ""}
              </span>
              <span
                aria-hidden
                className="relative flex h-5 w-full items-center justify-center"
              >
                {index > 0 && (
                  <span
                    className={cn(
                      "absolute top-1/2 right-1/2 left-[-50%] h-0.5 -translate-y-1/2",
                      step.reached ? "bg-ink" : "bg-line",
                    )}
                  />
                )}
                <span
                  className={cn(
                    "relative size-3.5 rounded-full border-2",
                    step.reached
                      ? "border-ink bg-ink"
                      : "border-line bg-[var(--background)]",
                    current && cn("size-4 ring-[3px] ring-current", toneText),
                  )}
                />
              </span>
              <span aria-hidden className="mt-1 text-[11px] text-ink-muted">
                {step.shortLabel}
              </span>
              <span className="sr-only">{step.description}</span>
            </li>
          );
        })}
      </ol>
    </li>
  );
}

/** Funnel across companies, then each company's own steps with the real time between them. */
export function JourneyViews({
  view,
  fill = false,
}: {
  view: HealthView;
  fill?: boolean;
}) {
  return (
    <div
      className={cn(
        "space-y-4",
        fill &&
          "fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:gap-3 fit:space-y-0",
      )}
    >
      <p className="max-w-prose text-base font-semibold text-ink fit:max-w-none fit:shrink-0 fit:text-sm">
        {view.journeyAnswer}
      </p>
      <div className="grid grid-cols-1 items-stretch gap-4 fit:min-h-0 fit:flex-1 xl:grid-cols-2">
        <Funnel view={view} fill={fill} />
        <AnalysisPanel
          fill={fill}
          id="health-journeys"
          title="Journey of each company"
          description="Steps: company created, person invited, invite accepted, SDK key made, first run, runs every week. The time above each line is the real time since the step before."
          howToRead="filled dots are steps done; the ringed dot is where the company is now, in its status colour."
        >
          <ul className="space-y-4">
            {view.rows.map((row) => (
              <JourneyStrip key={row.id} row={row} />
            ))}
          </ul>
        </AnalysisPanel>
      </div>
    </div>
  );
}

function FailedBar({ activity }: { activity: ActivityView }) {
  if (activity.failedShare === null)
    return <span className="text-ink-muted">{activity.failedText}</span>;
  const usual = activity.usualFailedShare;
  return (
    <div className="min-w-36 space-y-1">
      <div aria-hidden className="relative h-2.5 rounded-full bg-bar-track">
        <div
          className="h-2.5 rounded-full bg-danger-solid"
          style={{
            width: `${activity.failedShare > 0 ? Math.max(activity.failedShare * 100, 1) : 0}%`,
          }}
        />
        {usual !== null && (
          <span
            className="absolute -top-1 h-4.5 w-0.5 bg-ink"
            style={{ left: `${usual * 100}%` }}
          />
        )}
      </div>
      <p>
        {activity.failedText}{" "}
        <span className="text-ink-muted">· usual {activity.usualText}</span>
      </p>
    </div>
  );
}

function RunsBars({
  activity,
  most,
}: {
  activity: ActivityView;
  most: number;
}) {
  const width = (runs: number) => (most > 0 ? `${(runs / most) * 100}%` : "0%");
  return (
    <div className="min-w-36 space-y-1">
      <div aria-hidden className="space-y-0.5">
        <div
          className="h-2 rounded-full bg-series-volume"
          style={{ width: width(activity.runsThisWeek) }}
        />
        <div
          className="h-2 rounded-full bg-series-earlier"
          style={{ width: width(activity.runsLastWeek) }}
        />
      </div>
      <p>{activity.runsText}</p>
    </div>
  );
}

function ActivityCells({
  activity,
  most,
}: {
  activity: ActivityView;
  most: number;
}) {
  return (
    <>
      <td data-label="Runs">
        <RunsBars activity={activity} most={most} />
      </td>
      <td data-label="Failed this week">
        <FailedBar activity={activity} />
      </td>
      <td data-label="Typical run time">
        {activity.runTimeText}
        {activity.runTimeNote && (
          <span className="block text-[12px] text-ink-muted">
            {activity.runTimeNote}
          </span>
        )}
      </td>
    </>
  );
}

function UnassignedActivity({
  row,
  most,
}: {
  row: UnassignedRow;
  most: number;
}) {
  return (
    <tr>
      <th scope="row" data-label="Producer">
        <span className="font-semibold">Unassigned (platform producers)</span>
        <span className="block text-[12px] font-normal text-ink-muted">
          the platform&apos;s own lab experiments; not a customer
        </span>
        <span className="sr-only">{row.activity.description}</span>
      </th>
      <ActivityCells activity={row.activity} most={most} />
      <td data-label="People signed in">—</td>
      <td data-label="SDK keys used">—</td>
    </tr>
  );
}

/** This week against last week and against the company's own usual failure rate. */
export function ActivityTable({
  view,
  fill = false,
}: {
  view: HealthView;
  fill?: boolean;
}) {
  const active = view.rows.filter((row) => row.active);
  const most = Math.max(
    0,
    ...active.flatMap((row) => [
      row.activity.runsThisWeek,
      row.activity.runsLastWeek,
    ]),
  );
  // The platform producers send far more runs than any company, so their row has its own
  // scale; on a shared one every company's bar would be a sliver.
  const unassignedMost = Math.max(
    view.unassigned.activity.runsThisWeek,
    view.unassigned.activity.runsLastWeek,
  );
  return (
    <AnalysisPanel
      fill={fill}
      id="health-activity"
      title="Activity of companies that have keys or runs"
      description="A week is the 7 days ending now; last week is the 7 days before that."
      answer={view.activityAnswer}
      howToRead={
        <>
          the blue bar is this week and the grey bar last week, on one scale for
          the companies and its own scale for the unassigned row. In the failure
          bar, red is this week&apos;s failed share and the black tick the
          company&apos;s usual share over the 4 weeks before. Run time comes
          from each run&apos;s own clock, from first step submitted to last step
          finished. Key use counts keys whose latest use was in the last 7 days:
          only the latest use is kept, refreshed at most every{" "}
          {Math.round(view.keyUseRefreshSeconds / 60)} minutes, so a key used
          earlier in the week and again today counts once. Runs record neither
          the person nor the key that sent them.
        </>
      }
    >
      {active.length === 0 && (
        <p className="mb-3 text-[13px] text-ink-muted">
          No company has an SDK key or a run yet.
        </p>
      )}
      <StackTableRegion label="Activity table">
        <table className="aw-stack-table w-full text-left text-[13px]">
          <caption className="sr-only">
            Run activity per company this week and last week
          </caption>
          <thead>
            <tr>
              <th scope="col">Company</th>
              <th scope="col">Runs: this week, last week</th>
              <th scope="col">Failed this week</th>
              <th scope="col">Typical run time</th>
              <th scope="col">People signed in, last 7 days</th>
              <th scope="col">SDK keys used, last 7 days</th>
            </tr>
          </thead>
          <tbody>
            {active.map((row) => (
              <tr key={row.id}>
                <th scope="row" data-label="Company">
                  <Link
                    href={row.href}
                    className="font-semibold text-ink underline-offset-2 hover:underline"
                  >
                    {row.name}
                  </Link>
                  <span className="sr-only">{row.activity.description}</span>
                </th>
                <ActivityCells activity={row.activity} most={most} />
                <td data-label="People signed in">{row.people}</td>
                <td data-label="SDK keys used">{row.keys}</td>
              </tr>
            ))}
            <UnassignedActivity row={view.unassigned} most={unassignedMost} />
          </tbody>
        </table>
      </StackTableRegion>
    </AnalysisPanel>
  );
}

/** The rules exactly as the worker applies them; the first that matches sets the status. */
export function RulesList({
  view,
  fill = false,
}: {
  view: HealthView;
  fill?: boolean;
}) {
  return (
    <AnalysisPanel
      fill={fill}
      id="health-rules"
      title="Why this status?"
      description={`The first rule that matches sets the status; key risks are added beside any status. Judged on the real calendar at ${new Date(view.asOf).toISOString().slice(11, 16)} UTC.`}
      howToRead="the tag on each rule is the colour its status is shown in. Percentages are of finished runs, which means completed or failed."
    >
      <ol className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        {view.rules.map((rule) => (
          <li key={rule.id} className="flex items-start gap-3 text-[13px]">
            <StatusBadge
              label={rule.id}
              tone={HEALTH_TONE[rule.tone]}
              appearance="dot"
            />
            <span className="sr-only">{HEALTH_TONE_LABEL[rule.tone]}.</span>
            <p>
              <strong className="font-semibold text-ink">{rule.name}.</strong>{" "}
              {rule.text}
            </p>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-[12px] text-ink-muted">
        Failed share this week is compared with the company&apos;s own share; a
        share shown as {percentWords(null)} is unknown, never zero.
      </p>
    </AnalysisPanel>
  );
}
