import Link from "next/link";
import { CircleX, GitCompareArrows } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { routes } from "@/lib/routes";
import type { RunPathsLoad } from "@/lib/run-analysis-load";
import type { PathComparisonData } from "@/lib/run-analysis-schema";
import {
  formatCount,
  pathCaveats,
  pathFootnote,
  pathHeader,
  pathLead,
  pathRows,
  sameServerChoices,
  type PathCell,
} from "@/lib/run-analysis-view";
import { cn } from "@/lib/utils";

/** Where the Home's links go; the model switcher's and the admin's scope are kept. */
export type HomeLinkState = {
  model?: string;
  unlabelled?: boolean;
  enterprise?: string;
};

const chip =
  "glass-raised inline-flex min-h-11 max-w-full min-w-0 items-center rounded-2xl px-4 py-2 text-sm font-medium wrap-anywhere text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40";
const current =
  "border-success-line bg-brand-soft font-semibold shadow-glow ring-2 ring-brand/40";

function Cell({ value, side }: { value: PathCell; side: "passed" | "failed" }) {
  if (value === null)
    return (
      <td className="px-2 py-2 align-top text-sm text-ink-subtle italic">
        (skipped)
      </td>
    );
  return (
    <td className="min-w-0 px-2 py-2 align-top text-sm break-words text-ink">
      <span className={cn(value.failed && "font-medium text-danger")}>
        {value.failed && (
          <CircleX className="mr-1 inline size-4 align-[-3px]" aria-hidden />
        )}
        {value.title}
        {value.failed && <span> — this step failed</span>}
      </span>
      {value.reason && (
        <span className="mt-0.5 block text-xs text-ink-muted">
          Recorded reason{side === "failed" ? " (most common)" : ""}: “
          {value.reason}”
        </span>
      )}
    </td>
  );
}

function Comparison({ comparison }: { comparison: PathComparisonData }) {
  const rows = pathRows(comparison);
  return (
    <div
      className="overflow-x-auto"
      role="region"
      aria-label="Steps of passed and failed runs"
      tabIndex={0}
    >
      <table className="w-full min-w-[18rem] table-fixed border-separate border-spacing-y-1">
        <caption className="sr-only">
          The most common path of passed runs beside the most common path of
          failed runs of {comparison.task_id}, one numbered row per step.
        </caption>
        <colgroup>
          <col className="w-9" />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr className="text-left align-bottom">
            <th scope="col" className="px-2 text-xs font-medium text-ink-muted">
              Step
            </th>
            <th scope="col" className="px-2 text-sm">
              <span className="block font-semibold text-success">
                Passed runs
              </span>
              <span className="block text-xs font-normal text-ink-muted">
                {pathHeader(comparison.passed_path)}
              </span>
            </th>
            <th scope="col" className="px-2 text-sm">
              <span className="block font-semibold text-danger">
                Failed runs
              </span>
              <span className="block text-xs font-normal text-ink-muted">
                {pathHeader(comparison.failed_path)}
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.flatMap((row) => [
            ...(row.difference
              ? [
                  <tr key={`label-${row.number}`}>
                    <td
                      colSpan={3}
                      className="rounded-t-xl bg-warning-soft px-3 pt-2 text-sm font-semibold text-warning"
                    >
                      <span aria-hidden>↓ </span>
                      {row.difference}
                    </td>
                  </tr>,
                ]
              : []),
            <tr
              key={row.number}
              data-difference={row.difference ? "true" : undefined}
              className={cn(
                row.difference ? "bg-warning-soft" : "bg-glass-inset",
              )}
            >
              <th
                scope="row"
                className="rounded-l-xl px-2 py-2 text-left align-top text-sm font-medium text-ink-muted tabular-nums"
              >
                {row.number}
                <span className="sr-only">. {row.description}</span>
              </th>
              <Cell value={row.passed} side="passed" />
              <Cell value={row.failed} side="failed" />
            </tr>,
          ])}
        </tbody>
      </table>
    </div>
  );
}

/**
 * "Passed vs failed paths" on the enterprise Home (M8): for one task, the most common path of
 * passed runs beside the most common path of failed runs, the same step on the same row.
 */
export function RunPathsPanel({
  load,
  links,
}: {
  load: RunPathsLoad;
  links: HomeLinkState;
}) {
  return (
    <GlassPanel
      as="section"
      aria-labelledby="run-paths"
      data-testid="run-paths"
    >
      <PanelHeader
        titleId="run-paths"
        icon={GitCompareArrows}
        title="Passed vs failed paths"
      />
      {load.kind === "unavailable" ? (
        <UnavailableState
          title="Passed and failed paths could not be read"
          reason={`${load.message} Nothing is shown rather than a guess; reload the page to try again.`}
        />
      ) : (
        <RunPathsBody load={load} links={links} />
      )}
    </GlassPanel>
  );
}

function RunPathsBody({
  load,
  links,
}: {
  load: Extract<RunPathsLoad, { kind: "ready" }>;
  links: HomeLinkState;
}) {
  const { report, comparableTasks } = load;
  if (comparableTasks.length === 0)
    return (
      <EmptyState
        title="Nothing to compare yet"
        detail="No task in this scope has both a passed and a failed run, so there is no pair of paths to set side by side."
      />
    );
  const comparison = report.comparison;
  const servers = report.task_id
    ? sameServerChoices(report.server_outcomes)
    : [];
  return (
    <div className="space-y-4">
      <nav aria-label="Task to compare" className="flex flex-wrap gap-2">
        {comparableTasks.map((task) => (
          <Link
            key={task.task_id}
            href={routes.liveOverview({ ...links, task: task.task_id })}
            aria-current={task.task_id === report.task_id ? "page" : undefined}
            className={cn(chip, task.task_id === report.task_id && current)}
          >
            {task.task_id} · {formatCount(task.passed)} passed,{" "}
            {formatCount(task.failed)} failed
          </Link>
        ))}
      </nav>
      {report.task_id && report.server_outcomes.length > 1 && (
        <nav aria-label="Model server" className="flex flex-wrap gap-2">
          <Link
            href={routes.liveOverview({ ...links, task: report.task_id })}
            aria-current={report.model_server === null ? "page" : undefined}
            className={cn(chip, report.model_server === null && current)}
          >
            Every model server
          </Link>
          {report.server_outcomes.map((outcome) => (
            <Link
              key={outcome.model_server}
              href={routes.liveOverview({
                ...links,
                task: report.task_id ?? undefined,
                server: outcome.model_server,
              })}
              aria-current={
                report.model_server === outcome.model_server
                  ? "page"
                  : undefined
              }
              className={cn(
                chip,
                report.model_server === outcome.model_server && current,
              )}
            >
              Only {outcome.model_server} · {formatCount(outcome.passed)}{" "}
              passed, {formatCount(outcome.failed)} failed
            </Link>
          ))}
        </nav>
      )}
      {comparison === null ? (
        <p
          className="text-base font-semibold text-ink"
          data-testid="run-paths-lead"
        >
          {report.task_id
            ? `Nothing to compare for ${report.task_id}${report.model_server ? ` on ${report.model_server}` : ""}: it needs at least one passed and one failed run.`
            : "Choose a task to compare its passed and failed runs."}
        </p>
      ) : (
        <>
          <p
            className="text-base font-semibold text-ink sm:text-lg"
            data-testid="run-paths-lead"
          >
            {pathLead(comparison)}
          </p>
          <p className="text-sm text-ink-muted">
            <span className="font-medium text-ink">How to read this:</span> read
            down both columns together. Each row is one step, in the order the
            runs took them, and the same step sits on the same row.
            &quot;(skipped)&quot; is a step that side never took; a highlighted
            row is a difference. Red marks a step that failed (the runner
            refused it or the tool failed). Model calls between the steps are
            left out.
          </p>
          {comparison.model_server === null && servers.length > 0 && (
            <p className="text-sm text-ink">
              Passed and failed runs here can differ by model server. For a
              closer comparison, choose{" "}
              {servers
                .map((server) => `“Only ${server.model_server}”`)
                .join(" or ")}{" "}
              above.
            </p>
          )}
          <Comparison comparison={comparison} />
          <p
            className="text-xs text-ink-muted"
            data-testid="run-paths-footnote"
          >
            {pathFootnote(comparison)}
          </p>
          <div className="glass-inset rounded-2xl p-3 sm:p-4">
            <h3 className="mb-1 text-[15px] font-semibold text-ink">
              What it doesn&apos;t prove
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
              {pathCaveats(comparison).map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
