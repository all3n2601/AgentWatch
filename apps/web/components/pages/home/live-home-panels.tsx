import {
  Database,
  Layers,
  ListChecks,
  TriangleAlert,
  Timer,
} from "lucide-react";
import {
  GlassPanel,
  InsetCard,
  PanelHeader,
} from "@/components/ui/glass-panel";
import { BarList } from "@/components/widgets/bar-list";
import { DonutChart } from "@/components/widgets/donut-chart";
import { StatCallout } from "@/components/widgets/stat";
import { modelStateDisplay, rulesVerdictLabel } from "@/lib/attribution-view";
import {
  attributionLowerBound,
  coverageNotes,
  stepsLowerBound,
  stepTimingNote,
  telemetryRatioText,
  UNAVAILABLE_PREFIX,
} from "@/lib/live-home-view";
import type { LiveOverview } from "@/lib/live-overview";
import { formatQuantity, formatSeconds } from "@/lib/measurement-format";
import type { Tone } from "@/lib/tone";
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

/** The three callouts above the evidence: run states, slowdown and host telemetry. */
export function LiveCallouts({ overview }: { overview: LiveOverview }) {
  const { states, telemetry, attributionCoverage } = overview;
  const stateTone: Tone = states.failed > 0 ? "warning" : "info";
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <StatCallout
        icon={ListChecks}
        tone={stateTone}
        label="Run states"
        value={`${count(states.completed)} completed · ${count(states.failed)} failed · ${count(states.cancelled)} cancelled · ${count(states.inProgress)} in progress`}
        detail="How each run ended, not whether its task passed"
      />
      <UnavailableCallout
        label="Largest observed slowdown"
        reading={overview.slowdown}
      />
      {telemetry.available ? (
        <StatCallout
          icon={Database}
          tone="info"
          label="Host telemetry"
          value={telemetryRatioText(
            telemetry.value.present,
            telemetry.value.of,
            attributionLowerBound(attributionCoverage),
          )}
          detail="Steps whose host telemetry was present, over steps with a recorded attribution"
        />
      ) : (
        <UnavailableCallout label="Host telemetry" reading={telemetry} />
      )}
    </div>
  );
}

function UnavailableCallout({
  label,
  reading,
}: {
  label: string;
  reading: { available: false; reason: string };
}) {
  return (
    <GlassPanel padding="sm" className="rounded-2xl">
      <UnavailableRow label={label} reading={reading} />
    </GlassPanel>
  );
}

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

function RunStatesChart({ overview }: { overview: LiveOverview }) {
  const { states } = overview;
  return (
    <div>
      <Heading3>Run states</Heading3>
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
export function LiveEvidencePanel({ overview }: { overview: LiveOverview }) {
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
        <RunStatesChart overview={overview} />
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

function LearnedModel({ overview }: { overview: LiveOverview }) {
  const { learnedModel } = overview;
  if (!learnedModel.available)
    return (
      <div className="min-w-0">
        <Heading3>Learned model</Heading3>
        <UnavailableRow reading={learnedModel} />
      </div>
    );
  const { value } = learnedModel;
  const lowerBound = attributionLowerBound(overview.attributionCoverage);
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

/** Queue and execution totals, the learned model's reading, and the pass or fail gap. */
export function LiveDetailPanel({ overview }: { overview: LiveOverview }) {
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
        <LearnedModel overview={overview} />
        <UnavailableRow
          className="lg:col-span-2"
          label="Task pass or fail"
          reading={overview.outcomes}
        />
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
