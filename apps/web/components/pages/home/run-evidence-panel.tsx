import {
  Hourglass,
  Layers,
  Percent,
  TriangleAlert,
  CircleCheck,
} from "lucide-react";
import { BarsChart, DonutChart } from "@/components/charts/admin-charts";
import { Chip } from "@/components/ui/chip";
import {
  GlassPanel,
  InsetCard,
  PanelHeader,
} from "@/components/ui/glass-panel";
import { StatCallout } from "@/components/widgets/stat";
import { durationWords } from "@/lib/analysis-format";
import { homeRail } from "@/lib/live-home-rail";
import type { LiveOverview } from "@/lib/live-overview";
import { formatQuantity } from "@/lib/measurement-format";
import { cn } from "@/lib/utils";

const count = (value: number) => formatQuantity(value, "count");
/** Seconds as a plain length of time ("45 seconds", "3 minutes"), at least a second. */
const seconds = (value: number) => durationWords(Math.max(1000, value * 1000));

/**
 * The three callouts over the campus scene: how the runs ended, the share of finished runs that
 * failed, and the share of measured step time spent queued. Each is a count or a share of counts
 * the overview already holds; one that cannot be computed says "Not measured" and why.
 */
export function RunCallouts({ overview }: { overview: LiveOverview }) {
  const { states } = overview;
  const rail = homeRail(overview);
  const failure = rail.kpis.find((kpi) => kpi.id === "failure-share");
  const queue = rail.kpis.find((kpi) => kpi.id === "queue-share");
  return (
    <>
      <StatCallout
        icon={states.failed > 0 ? TriangleAlert : CircleCheck}
        tone={states.failed > 0 ? "warning" : "success"}
        label="Run outcomes"
        value={
          <>
            {count(states.completed)} completed · {count(states.failed)} failed
            {states.inProgress > 0 && ` · ${count(states.inProgress)} running`}
          </>
        }
      />
      {/* The lower callouts give way on a short window instead of sliding under the evidence
          panel; what they say is in the panel and the title block. */}
      <StatCallout
        className="hidden [@media(min-height:50rem)]:flex"
        icon={Percent}
        tone={failure?.value ? "warning" : "info"}
        label="Failure share"
        value={
          failure?.value == null ? "Not measured" : `${failure.value}% failed`
        }
        detail={failure?.hint}
      />
      <StatCallout
        className="hidden [@media(min-height:56rem)]:flex"
        icon={Hourglass}
        tone="info"
        label="Queue share"
        value={
          queue?.value == null ? "Not measured" : `${queue.value}% of step time`
        }
        detail={queue?.hint}
      />
    </>
  );
}

/**
 * How long the sampled steps waited against how long they ran, as two bars of one scale. Both
 * lengths are measured sums; the bars say nothing about cause, and a timing nobody measured
 * leaves its bar out instead of drawing it empty.
 */
function TimeSplit({
  queueSeconds,
  executionSeconds,
}: {
  queueSeconds: number | null;
  executionSeconds: number | null;
}) {
  const rows = [
    { label: "Waiting in queue", value: queueSeconds, tone: "bg-info-solid" },
    { label: "Executing", value: executionSeconds, tone: "bg-brand-strong" },
  ];
  const longest = Math.max(1, ...rows.map((row) => row.value ?? 0));
  return (
    <ul className="space-y-3">
      {rows.map((row) => (
        <li key={row.label} className="space-y-1">
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="font-medium text-ink">{row.label}</span>
            <span className="text-ink-muted tabular-nums">
              {row.value === null ? "not measured" : seconds(row.value)}
            </span>
          </div>
          <div aria-hidden className="h-2.5 rounded-full bg-bar-track">
            {row.value !== null && (
              <div
                className={cn("aw-grow h-full rounded-full", row.tone)}
                style={{
                  width: `${Math.max(2, (row.value / longest) * 100)}%`,
                }}
              />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

const summary = (items: readonly { label: string; value: number }[]) =>
  items.map((item) => `${item.label}: ${item.value}`).join(", ");

function Column({
  title,
  unit,
  children,
}: {
  title: string;
  unit?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-w-0 lg:px-4 lg:first:pl-0 lg:last:pr-0">
      <h3 className="mb-2 text-[15px] font-semibold text-ink">
        {title}{" "}
        {unit && (
          <span className="text-xs font-normal text-ink-muted">{unit}</span>
        )}
      </h3>
      {children}
    </div>
  );
}

/**
 * The evidence panel under the campus scene, in the layout of the research Overview: how many
 * runs each model had (or the steps by type when there is one model), how the runs ended and
 * where the steps' time went. Everything is read from the overview the Home already holds. The
 * figures are also written as text for a screen reader.
 */
export function RunEvidencePanel({
  overview,
  className,
}: {
  overview: LiveOverview;
  className?: string;
}) {
  const rail = homeRail(overview);
  const modelled = rail.models.length > 1;
  const left = modelled ? rail.models : rail.stepTypes;
  const empty = rail.outcomes.every((slice) => slice.value === 0);
  return (
    <GlassPanel
      as="section"
      aria-labelledby="home-evidence"
      padding="sm"
      className={className}
    >
      <PanelHeader
        compact
        titleId="home-evidence"
        icon={Layers}
        title="Run evidence"
        description="A live run records whether it finished, not whether its task passed."
        actions={
          // A model label can be 128 characters with no space to break at, so the chip is capped
          // and cut with an ellipsis; the whole label is its title and is on the page elsewhere.
          <Chip
            size="sm"
            className="max-w-64 sm:max-w-80"
            title={`${overview.selected.label ?? "No model recorded"} · ${count(overview.selected.runs)} runs`}
          >
            {overview.selected.label ?? "No model recorded"} ·{" "}
            {count(overview.selected.runs)} runs
          </Chip>
        }
      />
      <InsetCard className="grid gap-4 lg:grid-cols-3 lg:gap-0 lg:divide-x lg:divide-line">
        <Column
          title={modelled ? "Runs per model" : "Steps by type"}
          unit={modelled ? "runs" : "steps"}
        >
          {left.length === 0 ? (
            <p className="text-sm text-ink-muted">Nothing measured yet.</p>
          ) : (
            <BarsChart
              label={modelled ? "Runs per model" : "Steps by type"}
              items={left}
              horizontal
              compact
              height={Math.min(120, Math.max(72, left.length * 26 + 16))}
            />
          )}
          <p className="sr-only">
            {modelled ? "Runs per model" : "Steps by type"}: {summary(left)}.
          </p>
        </Column>
        <Column title="How runs ended" unit="runs">
          <DonutChart
            label="How runs ended"
            slices={rail.outcomes}
            height={empty ? 72 : 120}
          />
          <p className="sr-only">How runs ended: {summary(rail.outcomes)}.</p>
        </Column>
        <Column title="Where step time goes">
          <TimeSplit
            queueSeconds={rail.time.queueSeconds}
            executionSeconds={rail.time.executionSeconds}
          />
          <p className="sr-only">
            Step time: waiting{" "}
            {rail.time.queueSeconds === null
              ? "not measured"
              : seconds(rail.time.queueSeconds)}
            , executing{" "}
            {rail.time.executionSeconds === null
              ? "not measured"
              : seconds(rail.time.executionSeconds)}
            . Queue is delay before a step started; execution is wall time, not
            pure useful work.
          </p>
        </Column>
      </InsetCard>
    </GlassPanel>
  );
}
