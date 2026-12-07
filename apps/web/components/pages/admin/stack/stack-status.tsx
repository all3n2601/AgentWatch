import { Clock, Cloud, Database, Server, type LucideIcon } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { StatusBadge } from "@/components/ui/status-badge";
import type {
  StackCheck,
  StackTone,
  StackView,
} from "@/lib/admin-stack-health";
import type { Tone } from "@/lib/tone";
import { Answer } from "../analysis/analysis-parts";

const BADGE_TONE: Record<StackTone, Tone> = {
  ok: "success",
  bad: "danger",
  unknown: "caution",
  info: "info",
};

const CHECK_ICON: Record<StackCheck["id"], LucideIcon> = {
  api: Server,
  database: Database,
  reports: Clock,
};

const CLOUD_ICON: Record<string, LucideIcon> = {
  "cloud-run": Cloud,
  "cloud-sql": Database,
};

/** A round icon beside a name; it is decoration, the name is always written out. */
function IconBubble({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span
      aria-hidden
      className="glass-raised grid size-8 shrink-0 place-items-center rounded-xl text-brand-ink"
    >
      <Icon className="size-4" />
    </span>
  );
}

/**
 * The stack half of the Health page: one sentence, the checks measured when the page loaded and
 * the Google Cloud metrics that are not connected yet (listed, never shown as zero). Each check
 * shows an icon, its status and its figure; the full explanation sits in the "i" beside it and
 * is also written for screen readers, so no wording is lost, only moved out of the way.
 */
export function StackStatus({ view }: { view: StackView }) {
  const checkedAt = view.checkedAt.slice(0, 16).replace("T", " ");
  return (
    <div className="shrink-0 space-y-2">
      <Answer>{view.answer}</Answer>
      <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] fit:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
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
              <p className="inline-flex items-center gap-1 text-xs text-ink-muted">
                <Clock className="size-3" aria-hidden />
                {checkedAt} UTC
                <span className="sr-only">, probed from the web server</span>
              </p>
            }
          />
          <ul className="grid gap-2 sm:grid-cols-3">
            {view.checks.map((check) => (
              <li
                key={check.id}
                className="glass-inset flex min-w-0 items-start gap-2.5 rounded-xl p-2.5"
              >
                <IconBubble icon={CHECK_ICON[check.id]} />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-sm font-semibold text-ink">
                      {check.name}
                    </p>
                    <InfoTip label={`About ${check.name}`}>
                      {check.detail}
                    </InfoTip>
                  </div>
                  {/* A status such as "under a minute ago" is long: let it wrap inside its tile. */}
                  <StatusBadge
                    label={check.status}
                    tone={BADGE_TONE[check.tone]}
                    className="max-w-full shrink whitespace-normal"
                  />
                  {check.metric && (
                    <p className="text-xs text-ink-muted tabular-nums">
                      {check.metric}
                    </p>
                  )}
                  <span className="sr-only">{check.detail}</span>
                </div>
              </li>
            ))}
          </ul>
        </GlassPanel>
        <GlassPanel
          as="section"
          aria-labelledby="stack-gcp-heading"
          padding="sm"
        >
          <PanelHeader
            compact
            titleId="stack-gcp-heading"
            title="Google Cloud"
            actions={<StatusBadge label="Not connected yet" tone="caution" />}
          />
          <ul className="grid gap-2 sm:grid-cols-2">
            {view.notConnected.map((item) => (
              <li
                key={item.id}
                className="glass-inset flex min-w-0 items-center gap-2.5 rounded-xl p-2.5"
              >
                <IconBubble icon={CLOUD_ICON[item.id] ?? Cloud} />
                <p className="min-w-0 flex-1 text-sm font-semibold text-ink">
                  {item.name}
                </p>
                <InfoTip label={`About ${item.name}`}>{item.detail}</InfoTip>
                <span className="sr-only">{item.detail}</span>
              </li>
            ))}
          </ul>
        </GlassPanel>
      </div>
    </div>
  );
}
