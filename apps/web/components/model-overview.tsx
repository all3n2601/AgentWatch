import Link from "next/link";
import { routes } from "@/lib/routes";
import { AssistantChat } from "@/components/assistant-chat";
import { WorkspacePage } from "@/components/shell/app-shell";
import { AssistantRail } from "@/components/shell/assistant-rail";
import { PageHeader } from "@/components/shell/page-header";
import { ModelOverviewRail } from "@/components/pages/home/model-overview-rail";
import { CampusLiveScene } from "@/components/widgets/campus-live-scene";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { campusStages, campusTraffic } from "@/lib/campus-status";
import { formatQuantity } from "@/lib/measurement-format";
import type { ModelOverview } from "@/lib/model-overview";
import { cn } from "@/lib/utils";

export type ModelOverviewState =
  | { status: "ready"; overview: ModelOverview }
  | { status: "unavailable"; reason: string }
  | { status: "no-models"; release: string };

const count = (value: number) => formatQuantity(value, "count");

function ModelSwitcher({ overview }: { overview: ModelOverview }) {
  if (overview.models.length < 2) return null;
  return (
    <nav aria-label="Agent model" className="flex flex-wrap gap-2">
      {overview.models.map((option) => {
        const current = option.id === overview.model.id;
        return (
          <Link
            key={option.id}
            href={routes.overview(option.id)}
            aria-current={current ? "page" : undefined}
            className={cn(
              "glass-raised inline-flex h-11 items-center rounded-full px-4 text-sm font-medium text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
              current && "border-success-line bg-brand-soft shadow-glow",
            )}
          >
            {option.name} · {count(option.runs)} runs
          </Link>
        );
      })}
    </nav>
  );
}

function ReadyOverview({ overview }: { overview: ModelOverview }) {
  return (
    // In the one-screen layout the scene sits beside the rail of figures and charts; each fills
    // the height (the rail scrolls inside itself) and the page does not scroll. Narrower
    // screens stack them.
    <div className="grid gap-4 fit:h-full fit:grid-cols-[minmax(0,1.35fr)_minmax(17rem,1fr)]">
      <CampusLiveScene
        className="min-w-0 fit:min-h-0"
        header={
          <PageHeader
            title={`${overview.model.name} performance across all runs`}
            scope={
              <>
                {count(overview.runs)} runs · {count(overview.steps)} measured
                steps ·{" "}
                <span title={overview.release} className="whitespace-nowrap">
                  {overview.releaseName}
                </span>
              </>
            }
            actions={<ModelSwitcher overview={overview} />}
          />
        }
        stages={campusStages(overview)}
        traffic={campusTraffic(overview)}
        caption={`Recorded in ${overview.releaseName}, not live traffic`}
        labels={{
          gateway: "Agent gateway",
          model: `${overview.model.name} · ${count(overview.runs)} runs`,
          retrieval: "Retrieval",
          cpuTool: "CPU tool",
          complete: "Complete",
        }}
      />
      <ModelOverviewRail overview={overview} className="fit:min-h-0" />
    </div>
  );
}

/** The Overview page: one agent model's runs in the selected dataset release. */
export function ModelOverviewPage({
  state,
  chatEnabled,
}: {
  state: ModelOverviewState;
  /** Whether the server has an assistant endpoint configured. */
  chatEnabled: boolean;
}) {
  return (
    <WorkspacePage
      rail={
        state.status === "ready" ? (
          <AssistantRail defaultOpen="wide">
            <AssistantChat
              enabled={chatEnabled}
              suggestions={[
                `Show me the failed runs for ${state.overview.model.name}`,
                "Which stage has the most excess wait?",
                "How much slower is mixed contention than clean?",
              ]}
            />
          </AssistantRail>
        ) : undefined
      }
    >
      {state.status === "ready" && <ReadyOverview overview={state.overview} />}
      {state.status === "unavailable" && (
        <div className="space-y-6">
          <PageHeader title="Overview" />
          <UnavailableState
            title="Dataset unavailable"
            reason={
              <>
                {state.reason} The Overview reads the dataset release: run{" "}
                <code>make pull-dataset</code>, or set{" "}
                <code>AGENTWATCH_DATASET_DIR</code>.
              </>
            }
          />
        </div>
      )}
      {state.status === "no-models" && (
        <div className="space-y-6">
          <PageHeader title="Overview" scope={state.release} />
          <EmptyState
            title="No agent-model runs"
            detail="This release has no runs that record an agent model, so there is no model population to summarise."
          />
        </div>
      )}
    </WorkspacePage>
  );
}
