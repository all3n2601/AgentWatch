import { Database, Layers, ListOrdered, ScrollText, Timer } from "lucide-react";
import { InsightPanel } from "@/components/insight-panel";
import { BarsChart, StepTimeChart } from "@/components/charts/admin-charts";
import { ChartPanel, summaryOf } from "@/components/pages/admin/chart-panel";
import { stepStack, stepTypeShares } from "@/lib/run-step-charts";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { ListTopRow } from "@/components/pages/admin/list/summary-parts";
import { StatStrip } from "@/components/widgets/stat";
import type { RunDetailModel } from "@/lib/run-detail";
import { StepTiming } from "./step-timing";

function RunSummaryStrip({ model }: { model: RunDetailModel }) {
  const { totals } = model;
  return (
    <StatStrip
      stacked
      label="Run timing summary"
      items={[
        {
          id: "total",
          icon: Timer,
          value: <StepTiming seconds={totals.stepSeconds} />,
          label: "profiled step time",
        },
        {
          id: "queue",
          icon: Layers,
          value: <StepTiming seconds={totals.queueSeconds} />,
          label: `queue over ${totals.measuredQueueSteps} measured steps`,
        },
        totals.attributedSteps === null
          ? {
              id: "attribution",
              icon: ListOrdered,
              value: `${totals.measuredQueueSteps}/${totals.totalSteps}`,
              label: "steps with a queue reading",
            }
          : {
              id: "attribution",
              icon: ListOrdered,
              value: `${totals.attributedSteps}/${totals.totalSteps}`,
              label: "excess-wait steps",
            },
        {
          id: "telemetry",
          icon: Database,
          tone: model.telemetry.tone,
          value: "",
          label: (
            <span title={model.telemetry.detail}>
              {model.telemetry.label}
              <span className="block text-xs text-ink-muted">
                {model.telemetry.detail}
              </span>
            </span>
          ),
        },
      ]}
    />
  );
}

/** Time per step and steps by type, from the steps this run recorded. */
function StepCharts({
  model,
  summary,
}: {
  model: RunDetailModel;
  /** The run's figures, drawn beside the charts in one row. */
  summary: React.ReactNode;
}) {
  if (model.steps.length === 0) return summary;
  const stack = stepStack(model.steps);
  const types = stepTypeShares(model.steps);
  const notes = [
    stack.untimed > 0 &&
      `${stack.untimed} ${stack.untimed === 1 ? "step has" : "steps have"} no timing measured and ${stack.untimed === 1 ? "is" : "are"} not drawn.`,
    stack.partial > 0 &&
      `${stack.partial} drawn ${stack.partial === 1 ? "step has" : "steps have"} only one of the two timings; the other is shown as no bar, not as measured zero.`,
    stack.omitted > 0 &&
      `${stack.omitted} more timed ${stack.omitted === 1 ? "step is" : "steps are"} not drawn.`,
  ].filter(Boolean);
  return (
    <ListTopRow chartCount={stack.labels.length > 0 ? 2 : 1} summary={summary}>
      {stack.labels.length > 0 && (
        <ChartPanel
          compact
          id="run-step-time"
          title="Time per step"
          note={`Measured seconds each step waited in the queue and then ran, in the order the run recorded them. Queue is delay before the step started; execution is wall time, not pure useful work. ${notes.join(" ")}`}
          summary={`Time per step, in seconds, queue then execution: ${stack.labels.map((label, i) => `${label} ${stack.queue[i]} then ${stack.execution[i]}`).join("; ")}. ${notes.join(" ")}`}
        >
          <StepTimeChart
            label="Queue and execution time per step"
            labels={stack.labels}
            queue={stack.queue}
            execution={stack.execution}
            height={Math.min(200, Math.max(130, stack.labels.length * 18 + 54))}
          />
        </ChartPanel>
      )}
      <ChartPanel
        compact
        id="run-step-types"
        title="Steps by type"
        delay={90}
        note="How many of this run's steps were model calls, tool calls, retrievals or other."
        summary={`Steps by type: ${summaryOf(types)}.`}
      >
        <BarsChart
          label="Steps by type"
          items={types}
          horizontal
          height={Math.min(200, Math.max(110, types.length * 30 + 24))}
        />
      </ChartPanel>
    </ListTopRow>
  );
}

/**
 * The run's totals, the optional AI summary and the scope notes that qualify every figure on
 * the page. Kept off the Diagnosis tab so the ranked steps and their evidence fit one screen.
 */
export function SummaryTab({
  model,
  insightsEnabled,
}: {
  model: RunDetailModel;
  /** Whether the server has an AI endpoint configured. */
  insightsEnabled: boolean;
}) {
  const scopeNotes = [...model.notes, ...model.limitations];
  return (
    <div className="space-y-4">
      <StepCharts model={model} summary={<RunSummaryStrip model={model} />} />
      {insightsEnabled && (
        <InsightPanel request={{ kind: "run", runId: model.runId }} />
      )}
      <GlassPanel as="section" aria-labelledby="run-limitations">
        <PanelHeader
          titleId="run-limitations"
          icon={ScrollText}
          title="Scope and limitations"
          description="What the figures on this page cover and how they were measured."
        />
        {scopeNotes.length > 0 ? (
          <ul className="list-disc space-y-1 pl-5 text-sm text-ink-muted">
            {/* Notes and limitations may repeat text, so the position is part of the key. */}
            {scopeNotes.map((note, index) => (
              <li key={`${index}:${note}`}>{note}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-ink-muted">
            No scope notes or limitations were recorded for this run.
          </p>
        )}
      </GlassPanel>
    </div>
  );
}
