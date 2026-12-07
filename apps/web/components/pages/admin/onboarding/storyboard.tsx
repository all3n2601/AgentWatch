"use client";

import { AlertCircle, Check } from "lucide-react";
import { BarsChart } from "@/components/charts/admin-charts";
import { StatusBadge } from "@/components/ui/status-badge";
import { EntityCard } from "@/components/pages/admin/list/entity-card";
import { nameInitials } from "@/lib/admin-enterprise-list-view";
import {
  CHAPTERS,
  chapterSummary,
  liveTotals,
  parseInvitees,
  type ChapterId,
  type Draft,
} from "@/lib/enterprise-draft";
import { LABELS } from "@/lib/enterprise-profile";
import { cn } from "@/lib/utils";

export type ChapterState = "current" | "done" | "skipped" | "error" | "todo";

/** The storyboard: one card per chapter down a rail, each saying what has been entered so far. */
export function StoryboardStrip({
  draft,
  states,
  onSelect,
}: {
  draft: Draft;
  states: Record<ChapterId, ChapterState>;
  onSelect: (chapter: ChapterId) => void;
}) {
  return (
    <nav
      aria-label="Onboarding chapters"
      className="min-w-0 lg:sticky lg:top-0"
    >
      <ol className="flex gap-2 overflow-x-auto pb-1 lg:flex-col lg:gap-0 lg:overflow-visible lg:pb-0">
        {CHAPTERS.map((chapter, index) => {
          const state = states[chapter.id];
          const summary = chapterSummary(draft, chapter.id);
          return (
            <li
              key={chapter.id}
              className="relative min-w-52 flex-1 lg:min-w-0 lg:flex-none"
            >
              {index < CHAPTERS.length - 1 && (
                <span
                  aria-hidden
                  className={cn(
                    "absolute top-11 left-[1.65rem] hidden h-[calc(100%-1.5rem)] w-0.5 rounded-full lg:block",
                    state === "done" || state === "skipped"
                      ? "bg-brand-strong/60"
                      : "bg-line",
                  )}
                />
              )}
              <button
                type="button"
                onClick={() => onSelect(chapter.id)}
                aria-current={state === "current" ? "step" : undefined}
                className={cn(
                  "relative flex w-full items-start gap-3 rounded-2xl border p-3 text-left transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
                  state === "current"
                    ? "border-success-line bg-brand-soft shadow-glow"
                    : "border-transparent hover:bg-glass",
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    "mt-0.5 grid size-7 shrink-0 place-items-center rounded-full border text-xs font-semibold",
                    state === "done" &&
                      "aw-pop border-transparent bg-brand-strong text-white",
                    state === "skipped" &&
                      "border-line bg-bar-track text-ink-muted",
                    state === "error" &&
                      "border-transparent bg-danger-solid text-white",
                    state === "current" &&
                      "border-brand-strong bg-glass-strong text-brand-ink",
                    state === "todo" && "border-line bg-glass text-ink-muted",
                  )}
                >
                  {state === "done" ? (
                    <Check className="size-4" />
                  ) : state === "error" ? (
                    <AlertCircle className="size-4" />
                  ) : (
                    index + 1
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold text-ink">
                    {chapter.title}
                    <span className="sr-only">
                      {state === "done" && ", done"}
                      {state === "skipped" && ", skipped"}
                      {state === "error" && ", needs a fix"}
                    </span>
                  </span>
                  <span className="block text-xs text-ink-muted [overflow-wrap:anywhere]">
                    {summary ?? chapter.about}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** The enterprise as it will look in the list, filling in as the draft is typed. */
export function LiveCard({ draft }: { draft: Draft }) {
  const totals = liveTotals(draft);
  const invitees = parseInvitees(draft.invitees).emails.length;
  const perCluster = draft.infrastructure.clusters
    .map((row) => ({
      label: row.name.trim(),
      value: Number(row.nodeCount) * Number(row.gpusPerNode),
    }))
    .filter(
      (item) =>
        item.label !== "" && Number.isFinite(item.value) && item.value > 0,
    );
  const tier = draft.company.tier as keyof typeof LABELS.tier | "";
  return (
    <div className="space-y-4" aria-label="Preview of the enterprise">
      <EntityCard
        avatar={nameInitials(draft.name || "New")}
        title={draft.name.trim() || "New enterprise"}
        subtitle={
          <span className="font-mono">{draft.slug.trim() || "slug"}</span>
        }
        badge={
          <StatusBadge label={tier ? LABELS.tier[tier] : "Draft"} tone="info" />
        }
        stats={[
          { label: "Clusters", value: totals.clusters },
          { label: "Nodes", value: totals.nodes.toLocaleString("en-US") },
          { label: "GPUs", value: totals.gpus.toLocaleString("en-US") },
        ]}
        footer={
          <span className="flex flex-wrap justify-between gap-x-3">
            <span>
              {totals.vram_gb === null
                ? totals.gpus === 0
                  ? "No GPUs declared"
                  : "GPU memory not fully declared"
                : `${(totals.vram_gb / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 })} TB GPU memory`}
            </span>
            <span>{invitees} to invite</span>
          </span>
        }
        action={
          <p className="text-xs text-ink-muted">
            How it will look in the Enterprises list. Everything here is
            declared by you, not measured.
          </p>
        }
      />
      {perCluster.length > 0 && (
        <section
          aria-labelledby="live-gpus-heading"
          className="glass-panel space-y-2 rounded-2xl p-4"
        >
          <h3
            id="live-gpus-heading"
            className="text-[15px] font-semibold text-ink"
          >
            GPUs by cluster
          </h3>
          <BarsChart
            label="Declared GPUs by cluster"
            items={perCluster}
            horizontal
            height={Math.max(90, perCluster.length * 34 + 30)}
          />
          <p className="sr-only">
            {perCluster
              .map((item) => `${item.label}: ${item.value}`)
              .join(", ")}
            .
          </p>
        </section>
      )}
    </div>
  );
}
