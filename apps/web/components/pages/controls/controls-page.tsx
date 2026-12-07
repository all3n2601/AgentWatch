import { ConcurrencyControls } from "@/components/concurrency-controls";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";

/**
 * Concurrency controls on the workspace shell. The versioned-policy editor
 * (components/concurrency-controls.tsx) fills the height under the header on a screen that fits
 * the page to the window; its lists scroll inside themselves.
 */
export function ControlsPage() {
  return (
    <WorkspacePage>
      <div className="flex flex-col gap-3 fit:h-full fit:min-h-0">
        <PageHeader
          compact
          title="Controls"
          description="Platform setting for AgentWatch's own test runner, not an enterprise control"
          info="Versioned manual concurrency limits for coding-agent runs. Enterprises cannot change them, and they do not limit an enterprise's own agents. A change applies to runs admitted after it is saved."
        />
        <div className="fit:min-h-0 fit:flex-1">
          <ConcurrencyControls />
        </div>
      </div>
    </WorkspacePage>
  );
}
