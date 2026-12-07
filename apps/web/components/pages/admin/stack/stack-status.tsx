import { Clock, Cloud, Database, Server, type LucideIcon } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { StatusBadge, TONE_DOT } from "@/components/ui/status-badge";
import type {
  StackCheck,
  StackTone,
  StackView,
} from "@/lib/admin-stack-health";
import type { Tone } from "@/lib/tone";
import { cn } from "@/lib/utils";

const BADGE_TONE: Record<StackTone, Tone> = {
  ok: "success",
  bad: "danger",
  unknown: "caution",
  info: "info",
};

const BUBBLE_TONE: Record<StackTone, string> = {
  ok: "bg-success-soft text-success",
  bad: "bg-danger-soft text-danger",
  unknown: "bg-caution-soft text-caution",
  info: "bg-info-soft text-info",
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

/** One word for the whole stack, from the two probes; the last report's age is not judged. */
function overall(checks: readonly StackCheck[]): { label: string; tone: Tone } {
  const probes = checks.filter((check) => check.id !== "reports");
  if (probes.some((check) => check.tone === "bad"))
    return { label: "Something is down", tone: "danger" };
  if (probes.some((check) => check.tone !== "ok"))
    return { label: "Not fully checked", tone: "caution" };
  return { label: "Everything answering", tone: "success" };
}

/** A round icon beside a name; it is decoration, the name is always written out. */
function IconBubble({
  icon: Icon,
  className,
}: {
  icon: LucideIcon;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-xl",
        className ?? "glass-raised text-brand-ink",
      )}
    >
      <Icon className="size-[18px]" />
    </span>
  );
}

/** A status dot; a healthy one pulses (unless the person asked for less motion). */
function StatusDot({ tone }: { tone: StackTone }) {
  const dot = TONE_DOT[BADGE_TONE[tone]];
  return (
    <span aria-hidden className="relative flex size-2.5 shrink-0">
      {tone === "ok" && (
        <span
          className={cn(
            "absolute inline-flex size-full rounded-full opacity-60 motion-safe:animate-ping",
            dot,
          )}
        />
      )}
      <span className={cn("relative inline-flex size-2.5 rounded-full", dot)} />
    </span>
  );
}

/**
 * The stack half of the Health page: the checks measured when the page loaded and the Google
 * Cloud metrics that are not connected yet (listed, never shown as zero). Each check is a tile
 * with an icon, a pulsing status dot and its figure; one pill says whether the whole stack is
 * answering. The full explanation sits in the "i" beside each tile and is also written for
 * screen readers, so no wording is lost, only moved out of the way.
 */
export function StackStatus({ view }: { view: StackView }) {
  const checkedAt = view.checkedAt.slice(11, 16);
  const state = overall(view.checks);
  return (
    <div className="shrink-0">
      <p data-slot="analysis-answer" className="sr-only">
        {view.answer}
      </p>
      <div className="grid gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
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
                className="flex min-w-0 flex-col gap-1.5 rounded-xl border border-dashed border-line p-2.5"
              >
                <div className="flex items-center gap-2.5">
                  <IconBubble
                    icon={CLOUD_ICON[item.id] ?? Cloud}
                    className="bg-bar-track text-ink-muted"
                  />
                  <p className="min-w-0 flex-1 text-sm font-semibold text-ink">
                    {item.name}
                  </p>
                  <InfoTip label={`About ${item.name}`}>{item.detail}</InfoTip>
                </div>
                <p className="text-base leading-tight font-semibold text-ink-muted">
                  Not connected
                </p>
                <span className="sr-only">{item.detail}</span>
              </li>
            ))}
          </ul>
        </GlassPanel>
      </div>
    </div>
  );
}
