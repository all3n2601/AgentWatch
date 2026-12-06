import { Cloud } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import type { StackTone, StackView } from "@/lib/admin-stack-health";
import type { Tone } from "@/lib/tone";
import { Answer } from "../analysis/analysis-parts";

const BADGE_TONE: Record<StackTone, Tone> = {
  ok: "success",
  bad: "danger",
  unknown: "caution",
  info: "info",
};

/**
 * The stack half of the Health page: one sentence, the checks that were measured when the page
 * loaded, and the Google Cloud metrics that are not connected yet (listed, never shown as zero).
 */
export function StackStatus({ view }: { view: StackView }) {
  const checkedAt = view.checkedAt.slice(0, 16).replace("T", " ");
  return (
    <div className="shrink-0 space-y-3">
      <Answer>{view.answer}</Answer>
      <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <GlassPanel as="section" aria-labelledby="stack-checks-heading">
          <PanelHeader
            compact
            titleId="stack-checks-heading"
            title="Service checks"
            description={`Probed from the web server when this page loaded, ${checkedAt} UTC.`}
          />
          <ul className="divide-y divide-line">
            {view.checks.map((check) => (
              <li
                key={check.id}
                className="grid gap-1 py-2.5 first:pt-0 last:pb-0 sm:grid-cols-[11rem_minmax(0,1fr)] sm:gap-4"
              >
                <div className="space-y-1">
                  <p className="text-sm font-semibold text-ink">{check.name}</p>
                  <StatusBadge
                    label={check.status}
                    tone={BADGE_TONE[check.tone]}
                  />
                </div>
                <p className="text-[13px] text-ink-muted">{check.detail}</p>
              </li>
            ))}
          </ul>
        </GlassPanel>
        <GlassPanel as="section" aria-labelledby="stack-gcp-heading">
          <PanelHeader
            compact
            icon={Cloud}
            titleId="stack-gcp-heading"
            title="Google Cloud"
            description="Not connected yet"
          />
          <ul className="space-y-3">
            {view.notConnected.map((item) => (
              <li key={item.id} className="space-y-0.5">
                <p className="text-sm font-semibold text-ink">{item.name}</p>
                <p className="text-[13px] text-ink-muted">{item.detail}</p>
              </li>
            ))}
          </ul>
        </GlassPanel>
      </div>
    </div>
  );
}
