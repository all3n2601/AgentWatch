import { CircleCheck, CircleX, GitCompareArrows } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { routes } from "@/lib/routes";
import type { RunPathsLoad } from "@/lib/run-analysis-load";
import type {
  PathComparisonData,
  PathReportData,
} from "@/lib/run-analysis-schema";
import {
  noComparisonText,
  pathCaveats,
  pathFootnote,
  pathHeader,
  pathLead,
  pathRows,
  sameServerChoices,
  serverChoiceLabel,
  taskChoiceLabel,
  type PathCell,
} from "@/lib/run-analysis-view";
import { cn } from "@/lib/utils";
import { HowToRead } from "./how-to-read";
import { PathChoiceSelect, type PathChoice } from "./path-choice-select";

/** The anchor the page summary links to. */
export const RUN_PATHS_ID = "run-paths";

function Cell({ value, side }: { value: PathCell; side: "passed" | "failed" }) {
  if (value === null)
    return (
      <td className="px-2 py-2 align-top text-sm text-ink-muted italic">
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
        {value.failed && <span>: this step failed</span>}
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
          <col className="w-10" />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr className="text-left align-bottom">
            <th scope="col" className="px-2 text-xs font-medium text-ink-muted">
              Step
            </th>
            <th scope="col" className="px-2 text-sm">
              <span className="flex items-center gap-1.5 font-semibold text-ink">
                <CircleCheck className="size-4 shrink-0" aria-hidden />
                Passed runs
              </span>
              <span className="block text-xs font-normal text-ink-muted">
                {pathHeader(comparison.passed_path)}
              </span>
            </th>
            <th scope="col" className="px-2 text-sm">
              <span className="flex items-center gap-1.5 font-semibold text-danger">
                <CircleX className="size-4 shrink-0" aria-hidden />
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
                      className="rounded-t-xl border-l-4 border-caution-solid bg-caution-soft px-3 pt-2 text-sm font-semibold text-caution"
                    >
                      {row.difference}
                    </td>
                  </tr>,
                ]
              : []),
            <tr
              key={row.number}
              data-difference={row.difference ? "true" : undefined}
              className={cn(
                row.difference ? "bg-caution-soft" : "bg-glass-inset",
              )}
            >
              <th
                scope="row"
                className={cn(
                  "rounded-l-xl px-2 py-2 text-left align-top text-sm font-medium text-ink-muted tabular-nums",
                  row.difference && "border-l-4 border-caution-solid",
                )}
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

/** The task menu: every comparable task, and the requested one if it is not comparable. */
function taskChoices(
  report: PathReportData,
  comparableTasks: PathReportData["tasks"],
  enterprise: string | undefined,
): PathChoice[] {
  const choices = comparableTasks.map((task) => ({
    href: routes.analysis({ enterprise, task: task.task_id }),
    label: taskChoiceLabel(task),
  }));
  const requested = report.task_id;
  if (
    requested !== null &&
    !comparableTasks.some((task) => task.task_id === requested)
  ) {
    const listed = report.tasks.find((task) => task.task_id === requested);
    choices.push({
      href: routes.analysis({ enterprise, task: requested }),
      label: listed ? taskChoiceLabel(listed) : requested,
    });
  }
  return choices;
}

/** The model server menu: every server the task ran on, after "Every model server". */
function serverChoices(
  report: PathReportData & { task_id: string },
  enterprise: string | undefined,
): PathChoice[] {
  const task = report.task_id;
  const choices: PathChoice[] = [
    {
      href: routes.analysis({ enterprise, task }),
      label: "Every model server",
    },
    ...report.server_outcomes.map((outcome) => ({
      href: routes.analysis({ enterprise, task, server: outcome.model_server }),
      label: serverChoiceLabel(outcome),
    })),
  ];
  const requested = report.model_server;
  if (
    requested !== null &&
    !report.server_outcomes.some(
      (outcome) => outcome.model_server === requested,
    )
  )
    choices.push({
      href: routes.analysis({ enterprise, task, server: requested }),
      label: `Only ${requested}`,
    });
  return choices;
}

/**
 * "Passed vs failed paths" on the Analysis page (M8): for one task, the most common path of
 * passed runs beside the most common path of failed runs, the same step on the same row.
 */
export function RunPathsPanel({
  load,
  enterprise,
}: {
  load: RunPathsLoad;
  /** A platform admin's validated scope, kept on every menu choice. */
  enterprise: string | undefined;
}) {
  return (
    <GlassPanel
      as="section"
      aria-labelledby={`${RUN_PATHS_ID}-title`}
      id={RUN_PATHS_ID}
      data-testid="run-paths"
      padding="lg"
      className="scroll-mt-4"
    >
      <PanelHeader
        titleId={`${RUN_PATHS_ID}-title`}
        icon={GitCompareArrows}
        title="Passed vs failed paths"
      />
      {load.kind === "unavailable" ? (
        <UnavailableState
          title="Passed and failed paths could not be read"
          reason={`${load.message} Nothing is shown rather than a guess; reload the page to try again.`}
        />
      ) : (
        <RunPathsBody load={load} enterprise={enterprise} />
      )}
    </GlassPanel>
  );
}

function RunPathsBody({
  load,
  enterprise,
}: {
  load: Extract<RunPathsLoad, { kind: "ready" }>;
  enterprise: string | undefined;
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
  const taskId = report.task_id;
  const servers = taskId ? sameServerChoices(report.server_outcomes) : [];
  const showServers =
    taskId !== null &&
    (report.server_outcomes.length > 1 || report.model_server !== null);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-3">
        <PathChoiceSelect
          label="Task"
          choices={taskChoices(report, comparableTasks, enterprise)}
          current={routes.analysis({ enterprise, task: taskId ?? undefined })}
        />
        {showServers && (
          <PathChoiceSelect
            label="Model server"
            choices={serverChoices({ ...report, task_id: taskId }, enterprise)}
            current={routes.analysis({
              enterprise,
              task: taskId,
              server: report.model_server ?? undefined,
            })}
          />
        )}
      </div>
      {comparison === null ? (
        <p
          className="text-lg font-semibold text-ink"
          data-testid="run-paths-lead"
        >
          {noComparisonText(taskId, report.model_server)}
        </p>
      ) : (
        <>
          <div className="space-y-2">
            <p
              className="max-w-[70ch] text-lg font-semibold text-ink sm:text-xl"
              data-testid="run-paths-lead"
            >
              {pathLead(comparison)}
            </p>
            <HowToRead>
              read both columns down together. Each row is one step, in the
              order the runs took it, and the same step sits on the same row. An
              orange row is a step only one side took; red marks a step that
              failed (the runner refused it or the tool failed). Model calls
              between the steps are left out.
            </HowToRead>
            {comparison.model_server === null && servers.length > 0 && (
              <p className="max-w-[80ch] text-sm text-ink">
                Passed and failed runs here can differ by model server. For a
                closer comparison, choose{" "}
                {servers
                  .map((server) => `“Only ${server.model_server}”`)
                  .join(" or ")}{" "}
                in the Model server menu.
              </p>
            )}
          </div>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_20rem] xl:items-start">
            <div className="min-w-0 space-y-2">
              <Comparison comparison={comparison} />
              <p
                className="text-xs text-ink-muted"
                data-testid="run-paths-footnote"
              >
                {pathFootnote(comparison)}
              </p>
            </div>
            <div className="glass-inset rounded-2xl p-3 sm:p-4">
              <h3 className="mb-1 text-[15px] font-semibold text-ink">
                What it doesn&apos;t prove
              </h3>
              <ul className="list-disc space-y-1.5 pl-5 text-sm text-ink">
                {pathCaveats(comparison).map((caveat) => (
                  <li key={caveat}>{caveat}</li>
                ))}
              </ul>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
