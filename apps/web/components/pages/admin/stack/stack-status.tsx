import { Clock, Database, Server, type LucideIcon } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { StatusBadge } from "@/components/ui/status-badge";
import type { StackCheck, StackView } from "@/lib/admin-stack-health";
import type { Tone } from "@/lib/tone";
import { CloudPanel } from "./cloud-panel";
import { BUBBLE_TONE, IconBubble, StatusDot } from "./stack-parts";

const CHECK_ICON: Record<StackCheck["id"], LucideIcon> = {
  api: Server,
  database: Database,
  reports: Clock,
};

/** One word for the whole stack, from the two probes; the last report's age is not judged. */
function overall(checks: readonly StackCheck[]): { label: string; tone: Tone } {
  const probes = checks.filter((check) => check.id !== "reports");
  if (probes.some((check) => check.tone === "bad"))
    return { label: "Something is down", tone: "danger" };
  if (probes.some((check) => check.tone !== "ok"))
    return { label: "Not fully checked", tone: "caution" };
  return { label: "Everything answering", tone: "success" };
}

/**
 * The stack half of the Health page: the checks measured when the page loaded and the Google
 * Cloud metrics panel, which says when it could not read them (never shown as zero). Each check
 * is a tile with an icon, a pulsing status dot and its figure; one pill says whether the whole
 * stack is answering. The full explanation sits in the "i" beside each tile and is also written
 * for screen readers, so no wording is lost, only moved out of the way.
 */
export function StackStatus({ view }: { view: StackView }) {
  const checkedAt = view.checkedAt.slice(11, 16);
  const state = overall(view.checks);
  return (
    <div className="shrink-0">
      <p data-slot="analysis-answer" className="sr-only">
        {view.answer}
      </p>
      <p className="sr-only">{view.cloud.answer}</p>
      <div className="flex flex-col gap-3">
        <GlassPanel
          as="section"
          aria-labelledby="stack-checks-heading"
          padding="sm"
        >
          <PanelHeader
            compact
            titleId="stack-checks-heading"
            title="Service checks"
            actions={
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge label={state.label} tone={state.tone} />
                <p className="inline-flex items-center gap-1 text-xs text-ink-muted">
                  <Clock className="size-3" aria-hidden />
                  {checkedAt} UTC
                  <span className="sr-only">, probed from the web server</span>
                </p>
              </div>
            }
          />
          <ul className="grid gap-2 sm:grid-cols-3">
            {view.checks.map((check) => (
              <li
                key={check.id}
                className="glass-inset flex min-w-0 flex-col gap-1.5 rounded-xl p-2.5"
              >
                <div className="flex items-center gap-2.5">
                  <IconBubble
                    icon={CHECK_ICON[check.id]}
                    className={BUBBLE_TONE[check.tone]}
                  />
                  <p className="min-w-0 flex-1 text-sm font-semibold text-ink">
                    {check.name}
                  </p>
                  <InfoTip label={`About ${check.name}`}>
                    {check.detail}
                  </InfoTip>
                </div>
                <p className="flex flex-wrap items-center gap-x-2 text-base leading-tight font-semibold text-ink">
                  <StatusDot tone={check.tone} />
                  {check.status}
                  {check.metric && (
                    <span className="text-xs font-normal text-ink-muted tabular-nums">
                      {check.metric}
                    </span>
                  )}
                </p>
                <span className="sr-only">{check.detail}</span>
              </li>
            ))}
          </ul>
        </GlassPanel>
        <CloudPanel view={view.cloud} />
      </div>
    </div>
  );
}
