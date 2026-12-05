import { Ban, ChevronDown, Layers, TriangleAlert, Timer } from "lucide-react";
import {
  GlassPanel,
  InsetCard,
  PanelHeader,
} from "@/components/ui/glass-panel";
import { BarList } from "@/components/widgets/bar-list";
import { DonutChart } from "@/components/widgets/donut-chart";
import { modelStateDisplay, rulesVerdictLabel } from "@/lib/attribution-view";
import {
  attributionLowerBound,
  coverageNotes,
  groupWindowText,
  learnedModelPlacement,
  notMeasuredForLiveRuns,
  stepsLowerBound,
  stepTimingNote,
  telemetryRatioText,
  UNAVAILABLE_PREFIX,
} from "@/lib/live-home-view";
import type { LiveOverview } from "@/lib/live-overview";
import { formatQuantity, formatSeconds } from "@/lib/measurement-format";
import { cn } from "@/lib/utils";
import { UnavailableRow } from "./unavailable-row";

const count = (value: number) => formatQuantity(value, "count");
const plural = (value: number, noun: string) =>
  `${count(value)} ${noun}${value === 1 ? "" : "s"}`;

/** A lower-bound count is shown as "at least", never as the bare figure. */
const bounded = (text: string, lowerBound: boolean) =>
  lowerBound ? `at least ${text}` : text;

const STATE_COLORS = {
  completed: "var(--aw-success-solid)",
  failed: "var(--aw-danger-solid)",
  cancelled: "var(--aw-warning-solid)",
  inProgress: "var(--aw-info-solid)",
} as const;

function Heading3({ children, unit }: { children: string; unit?: string }) {
  return (
    <h3 className="mb-3 text-[15px] font-semibold text-ink">
      {children}
      {unit && (
        <>
          {" "}
          <span className="text-xs font-normal text-ink-muted">{unit}</span>
        </>
      )}
    </h3>
  );
}

function CallTypes({ overview }: { overview: LiveOverview }) {
  const { steps } = overview;
  return (
    <div className="min-w-0 lg:pr-4 2xl:pr-6">
      <Heading3 unit="steps">Call types</Heading3>
      {steps.available ? (
        <>
          <BarList label="Call types" items={steps.value.byType} />
          <p className="mt-2 text-xs text-ink-muted">
            {bounded(
              plural(steps.value.total, "step"),
              stepsLowerBound(steps.value),
            )}{" "}
            across {plural(overview.scope.stepRunsCovered, "run")}
          </p>
        </>
      ) : (
        <UnavailableRow reading={steps} />
      )}
    </div>
  );
}

function RuleBaseline({ overview }: { overview: LiveOverview }) {
  const { ruleBaseline } = overview;
  const lowerBound = attributionLowerBound(overview.attributionCoverage);
  return (
    <div className="min-w-0 lg:pr-4 2xl:pr-6">
      <Heading3 unit="steps">Rule baseline</Heading3>
      {ruleBaseline.available ? (
        <>
          <BarList
            label="Rule baseline"
            items={[
              {
                id: "cpu_sandbox",
                label: rulesVerdictLabel("cpu_sandbox"),
                value: ruleBaseline.value.cpuSandbox,
              },
              {
                id: "none",
                label: rulesVerdictLabel("none"),
                value: ruleBaseline.value.none,
              },
              ...(ruleBaseline.value.other > 0
                ? [
                    {
                      id: "other",
                      label: "Other verdict",
                      value: ruleBaseline.value.other,
                    },
                  ]
                : []),
            ]}
          />
          <p className="mt-2 text-xs text-ink-muted">
            {bounded(
              plural(ruleBaseline.value.of, "attributed step"),
              lowerBound,
            )}
            . A rule verdict, not a measured stage count.{" "}
            {ruleBaseline.value.note}{" "}
            <span className="break-all">({ruleBaseline.value.version})</span>
          </p>
        </>
      ) : (
        <UnavailableRow reading={ruleBaseline} />
      )}
    </div>
  );
}

function RunStatesChart({
  overview,
  listTruncated,
}: {
  overview: LiveOverview;
  listTruncated: boolean;
}) {
  const { states } = overview;
  return (
    <div className="min-w-0">
      <Heading3 unit="runs">Run states</Heading3>
      {/* The window beside the counts: these are the listed runs, not the whole history. */}
      <p
        data-testid="live-run-states-window"
        className="-mt-2 mb-3 max-w-[18rem] text-xs text-ink-muted"
      >
        {groupWindowText(overview.scope, overview.selected.runs, listTruncated)}
      </p>
      <DonutChart
        label="Run states"
        slices={[
          {
            id: "completed",
            label: "Completed",
            value: states.completed,
            color: STATE_COLORS.completed,
          },
          {
            id: "failed",
            label: "Failed",
            value: states.failed,
            color: STATE_COLORS.failed,
          },
          {
            id: "cancelled",
            label: "Cancelled",
            value: states.cancelled,
            color: STATE_COLORS.cancelled,
          },
          {
            id: "inProgress",
            label: "In progress",
            value: states.inProgress,
            color: STATE_COLORS.inProgress,
          },
        ]}
        size={112}
        legend="side"
      />
    </div>
  );
}

/** Call types, the rule baseline and run states for the selected model. */
export function LiveEvidencePanel({
  overview,
  listTruncated,
}: {
  overview: LiveOverview;
  listTruncated: boolean;
}) {
  const { selected } = overview;
  return (
    <GlassPanel as="section" aria-labelledby="live-evidence">
      <PanelHeader
        titleId="live-evidence"
        icon={Layers}
        title="Recorded run evidence"
        description="Counts of recorded runs and the steps they reported; nothing here is simulated or taken from the research dataset."
        actions={
          // Not a `Chip`, which truncates: a long label wraps here and is never cut off.
          <span
            title={selected.label ?? undefined}
            className="glass-raised inline-flex max-w-full min-w-0 items-center rounded-2xl px-3 py-1 text-[13px] wrap-anywhere text-ink"
          >
            {selected.displayName} · {plural(selected.runs, "run")}
          </span>
        }
      />
      <InsetCard className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] lg:gap-4 lg:divide-x lg:divide-line 2xl:gap-6">
        <CallTypes overview={overview} />
        <RuleBaseline overview={overview} />
        <RunStatesChart overview={overview} listTruncated={listTruncated} />
      </InsetCard>
    </GlassPanel>
  );
}

function Definition({
  term,
  unavailable = false,
  children,
}: {
  term: string;
  /** The value is a reason a figure is missing: muted like every other unavailable reading. */
  unavailable?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
      <dt className="text-sm text-ink-muted">{term}</dt>
      <dd
        className={cn(
          "text-sm",
          unavailable ? "text-ink-muted" : "font-medium tabular-nums text-ink",
        )}
      >
        {children}
      </dd>
    </div>
  );
}

function WaitingTime({ overview }: { overview: LiveOverview }) {
  const { steps } = overview;
  // The heading is the same element whether or not the figures exist, so the outline is stable.
  if (!steps.available)
    return (
      <div className="min-w-0">
        <Heading3>Queue and execution time</Heading3>
        <UnavailableRow reading={steps} />
      </div>
    );
  const { value } = steps;
  const note = stepTimingNote(value);
  const measured = (
    seconds: number | null,
    measuredSteps: number,
    what: string,
  ) =>
    seconds === null
      ? {
          unavailable: true,
          text: `${UNAVAILABLE_PREFIX}no finished step reported a measured ${what} time.`,
        }
      : {
          unavailable: false,
          text: `${formatSeconds(seconds)} over ${plural(measuredSteps, "step")}`,
        };
  const queue = measured(value.queueSeconds, value.queueMeasuredSteps, "queue");
  const execution = measured(
    value.executionSeconds,
    value.executionMeasuredSteps,
    "execution",
  );
  return (
    <div className="min-w-0">
      <Heading3>Queue and execution time</Heading3>
      <dl className="space-y-1.5">
        <Definition term="Queue time" unavailable={queue.unavailable}>
          {queue.text}
        </Definition>
        <Definition
          term="Execution wall time"
          unavailable={execution.unavailable}
        >
          {execution.text}
        </Definition>
      </dl>
      <p className="mt-2 text-xs text-ink-muted">
        Summed over the finished steps that reported the timing. A parent
        step&apos;s window contains its children&apos;s, so these sums cover
        leaf steps only, while Call types counts every step. Execution wall time
        is when a step ran, not only useful work.
        {note && <> {note}</>}
      </p>
    </div>
  );
}

function HostTelemetry({ overview }: { overview: LiveOverview }) {
  const { telemetry, attributionCoverage } = overview;
  return (
    <div className="min-w-0">
      <Heading3 unit="steps">Host telemetry</Heading3>
      {telemetry.available ? (
        <>
          <p className="text-base font-semibold text-ink tabular-nums">
            {telemetryRatioText(
              telemetry.value.present,
              telemetry.value.of,
              attributionLowerBound(attributionCoverage),
            )}
          </p>
          <p className="mt-2 text-xs text-ink-muted">
            Steps whose host telemetry was present, over steps with a recorded
            attribution.
          </p>
        </>
      ) : (
        <UnavailableRow reading={telemetry} />
      )}
    </div>
  );
}

/**
 * Shown only for a promoted model's readings; an unpromoted model is in the not-measured line,
 * and unread attributions are an unavailable reading of their own.
 */
function LearnedModel({
  learnedModel,
  lowerBound,
}: {
  learnedModel: Extract<LiveOverview["learnedModel"], { available: true }>;
  lowerBound: boolean;
}) {
  const { value } = learnedModel;
  return (
    <div className="min-w-0">
      <Heading3>Learned model</Heading3>
      <dl className="space-y-1.5">
        <Definition term="Served model state">
          {modelStateDisplay(value.state).label}
        </Definition>
        <Definition term="Predicted a cause">
          {bounded(count(value.predicted), lowerBound)}
        </Definition>
        <Definition term="Abstained">
          {bounded(count(value.abstained), lowerBound)}
        </Definition>
        <Definition term="Not scored">
          {bounded(count(value.unscored), lowerBound)}
        </Definition>
      </dl>
      <p className="mt-2 text-xs text-ink-muted">
        Over {bounded(plural(value.of, "attributed step"), lowerBound)}. A
        classifier output, not a calibrated confidence.
      </p>
    </div>
  );
}

/**
 * The figures live runs cannot supply, in one line rather than a card each: the slowdown and
 * the task result always, and the learned model's readings while it has none to show. The
 * summary names them; opening it gives each reason, so none reads as a zero.
 */
function NotMeasured({ overview }: { overview: LiveOverview }) {
  const items = notMeasuredForLiveRuns(overview);
  return (
    <details
      data-testid="live-not-measured"
      className="group rounded-xl border border-dashed border-line text-sm text-ink-muted lg:col-span-2"
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-start gap-2 rounded-xl px-3 py-2.5 outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 [&::-webkit-details-marker]:hidden">
        <Ban className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="font-medium text-ink">
            Not measured for live runs:
          </span>{" "}
          {items.map((item) => item.label).join(" · ")}
        </span>
        <span className="flex shrink-0 items-center gap-1 text-xs font-medium text-ink">
          Why
          <ChevronDown
            className="size-4 transition-transform group-open:rotate-180 motion-reduce:transition-none"
            aria-hidden
          />
        </span>
      </summary>
      <ul className="space-y-1.5 px-3 pb-3 pl-9 break-words">
        {items.map((item) => (
          <li key={item.label}>
            <span className="font-medium text-ink">{item.label}:</span>{" "}
            {item.reason}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Queue and execution totals and the attribution readings, then what is not measured. */
export function LiveDetailPanel({ overview }: { overview: LiveOverview }) {
  const { learnedModel } = overview;
  return (
    <GlassPanel as="section" aria-labelledby="live-detail">
      <PanelHeader
        titleId="live-detail"
        icon={Timer}
        title="Queue and execution time and attribution"
        description="Directly measured queue delay and execution wall time are kept apart from the attribution readings."
      />
      <InsetCard className="grid gap-6 lg:grid-cols-2 lg:gap-8">
        <WaitingTime overview={overview} />
        <HostTelemetry overview={overview} />
        {learnedModel.available ? (
          <LearnedModel
            learnedModel={learnedModel}
            lowerBound={attributionLowerBound(overview.attributionCoverage)}
          />
        ) : (
          // Unread attributions are an unavailable reading, not a figure live runs lack.
          learnedModelPlacement(overview) === "unavailable" && (
            <div className="min-w-0">
              <Heading3>Learned model</Heading3>
              <UnavailableRow reading={learnedModel} />
            </div>
          )
        )}
        <NotMeasured overview={overview} />
      </InsetCard>
    </GlassPanel>
  );
}

/** What could not be read and which figures are lower bounds; absent when nothing to say. */
export function LiveNotes({
  overview,
  readNotes,
}: {
  overview: LiveOverview;
  readNotes: readonly string[];
}) {
  const notes = [...readNotes, ...coverageNotes(overview)];
  if (notes.length === 0) return null;
  return (
    <GlassPanel as="section" aria-labelledby="live-notes" tone="warning">
      <PanelHeader
        titleId="live-notes"
        icon={TriangleAlert}
        title="Coverage notes"
        description="These figures are partial for the reasons below; none of them is shown as zero."
      />
      <ul className="list-disc space-y-1.5 pl-5 text-sm break-words text-ink">
        {notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </GlassPanel>
  );
}
