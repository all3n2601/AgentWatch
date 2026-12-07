"use client";

import * as React from "react";
import Link from "next/link";
import {
  Boxes,
  CircleCheck,
  Cpu,
  Database,
  Layers,
  Loader,
  Search,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { TabbedView, type TabbedViewTab } from "@/components/shell/tabbed-view";
import { GlassPanel } from "@/components/ui/glass-panel";
import { AlertBanner } from "@/components/widgets/alert-banner";
import { StatStrip } from "@/components/widgets/stat";
import { ListTopRow } from "@/components/pages/admin/list/summary-parts";
import { RunsTrendPanel } from "./runs-trend-panel";
import {
  EmptyState,
  ErrorState,
  Skeleton,
  UnavailableState,
} from "@/components/widgets/state-views";
import { displayName } from "@/lib/dataset-view";
import { formatQuantity } from "@/lib/measurement-format";
import { routes } from "@/lib/routes";

import {
  byNewestRow,
  DEFAULT_FILTERS,
  filterOptions,
  filterMenu,
  filterRows,
  MAX_QUERY_LENGTH,
  liveUnavailableDetail,
  mergeOlderSaved,
  parseOlderSaved,
  RUNS_PAGE_SIZE,
  runsSelectionQuery,
  summarizeRows,
  toggleCompare,
  UNATTRIBUTED,
  type FilterMenuValue,
  type RunsPageData,
  type RunsPageFilters,
  type RunsSelection,
  type RunsView,
  writeRunsQuery,
} from "@/lib/runs-page";
import {
  liveListFilter,
  liveMatchLine,
  noMatchDetail,
  savedMatchLine,
  sameLiveFilter,
} from "@/lib/runs-live-list";
import type { RunSource, StateGroup } from "@/lib/unified-runs";
import {
  CompareControls,
  CompareNote,
  CompareSelectionView,
} from "./run-compare";
import { RunPreview } from "./run-preview";
import { RunRow, RunRowHeader } from "./run-row";
import { useLiveRuns } from "./use-live-runs";

const count = (value: number) => formatQuantity(value, "count");

/** Matches the xl breakpoint, where the preview sits beside the list. */
const SIDE_BY_SIDE_QUERY = "(min-width: 80rem)";

type OlderSavedState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; message: string };

const SOURCE_OPTIONS: { value: RunSource | "all"; label: string }[] = [
  { value: "all", label: "All sources" },
  { value: "live", label: "Live" },
  { value: "saved", label: "Saved" },
];
const STATE_OPTIONS: { value: StateGroup | "all"; label: string }[] = [
  { value: "all", label: "Any state" },
  { value: "in_progress", label: "In progress" },
  { value: "done", label: "Done" },
  { value: "needs_attention", label: "Needs attention" },
];

/** A kind or resource menu entry; a value no loaded run has yet says so. */
function menuOption({ value, loaded }: FilterMenuValue) {
  const label = value === UNATTRIBUTED ? "None attributed" : displayName(value);
  return { value, label: loaded ? label : `${label} (not in loaded runs)` };
}

function isSource(value: string): value is RunSource | "all" {
  return SOURCE_OPTIONS.some((option) => option.value === value);
}
function isGroup(value: string): value is StateGroup | "all" {
  return STATE_OPTIONS.some((option) => option.value === value);
}

/**
 * Mirrors the selection into the address bar so a refresh or a shared link reopens it.
 * `replaceState` adds no history entry; other parameters (`view`, `enterprise`) are kept.
 * `liveBefore` is dropped once the shown live page is the newest one (a new search or State
 * filter reads from the newest page), so a reload reads the same page.
 */
function useSelectionInUrl(
  selection: RunsSelection,
  liveBefore: number | null,
) {
  const search = new URLSearchParams(runsSelectionQuery(selection)).toString();
  React.useEffect(() => {
    const url = new URL(window.location.href);
    writeRunsQuery(url, new URLSearchParams(search));
    if (liveBefore === null) url.searchParams.delete("liveBefore");
    if (url.href !== window.location.href)
      window.history.replaceState(window.history.state, "", url);
  }, [search, liveBefore]);
}

/**
 * The Runs page body: the header, filters and summary above two tabs, the run
 * list with a preview of the selected run, and the runs ticked for
 * comparison. Search and State are applied to live runs by the worker across
 * the whole live history (`useLiveRuns`); every other filter, and every filter
 * on saved runs, applies to the runs loaded so far. The filters, page,
 * previewed run and ticked runs live in the URL (see `RunsSelection`); values
 * that no longer match a loaded run fall back to the defaults. On `fit` screens
 * the page does not scroll; the list and the preview scroll inside their panels.
 */
export function RunsBrowser({
  data,
  initialSelection,
  initialView,
  header,
}: {
  data: RunsPageData;
  /** The selection parsed from the URL on the server. */
  initialSelection: RunsSelection;
  initialView: RunsView;
  /** Server-rendered page title and scope line. */
  header: React.ReactNode;
}) {
  // Rows loaded with the page, to drop ticked runs the URL names that are not loaded.
  const initialRows = () => [
    ...data.saved.rows,
    ...(data.live.status === "ready" ? data.live.rows : []),
  ];
  const [filters, setFilters] = React.useState<RunsPageFilters>(
    initialSelection.filters,
  );
  const [page, setPage] = React.useState(initialSelection.page);
  const [saved, setSaved] = React.useState(data.saved.rows);
  const [savedCursor, setSavedCursor] = React.useState(data.saved.nextCursor);
  const [older, setOlder] = React.useState<OlderSavedState>({
    status: "idle",
  });
  const [previewKey, setPreviewKey] = React.useState(
    initialSelection.previewKey,
  );
  const [compareKeys, setCompareKeys] = React.useState<string[]>(() => {
    const loaded = new Set(initialRows().map((row) => row.key));
    return initialSelection.compareKeys.filter((key) => loaded.has(key));
  });
  const olderRequest = React.useRef<AbortController | null>(null);
  const previewHeading = React.useRef<HTMLHeadingElement>(null);
  const previewId = React.useId();
  const listHeadingId = React.useId();
  const searchId = React.useId();
  const matchLinesId = React.useId();

  React.useEffect(() => () => olderRequest.current?.abort(), []);

  const {
    live,
    before: liveBefore,
    loading: liveLoading,
    retry: retryLive,
  } = useLiveRuns({
    initial: data.live,
    initialBefore: data.liveBefore,
    wanted: liveListFilter(filters),
    enterprise: data.enterprise,
  });
  // Rows read for an earlier filter are not listed while the new filter is read.
  const liveRows = React.useMemo(
    () => (live.status === "ready" && !liveLoading ? live.rows : []),
    [live, liveLoading],
  );
  const rows = React.useMemo(() => [...saved, ...liveRows], [saved, liveRows]);
  const options = React.useMemo(() => filterOptions(rows), [rows]);
  const filtered = React.useMemo(
    () => filterRows(rows, filters).sort(byNewestRow),
    [rows, filters],
  );
  const summary = React.useMemo(() => summarizeRows(filtered), [filtered]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / RUNS_PAGE_SIZE));
  const current = Math.min(page, pageCount - 1);
  const visible = filtered.slice(
    current * RUNS_PAGE_SIZE,
    (current + 1) * RUNS_PAGE_SIZE,
  );
  // The preview shows only a run on the visible page; otherwise the first one there.
  const previewRow =
    visible.find((row) => row.key === previewKey) ?? visible[0];
  const compareRows = compareKeys.flatMap(
    (key) => rows.find((row) => row.key === key) ?? [],
  );

  const selection: RunsSelection = {
    filters,
    page: current,
    previewKey: previewRow && previewRow.key === previewKey ? previewKey : null,
    compareKeys,
  };
  useSelectionInUrl(selection, liveBefore);

  const update = (next: Partial<RunsPageFilters>) => {
    setFilters((old) => ({ ...old, ...next }));
    setPage(0);
  };

  function preview(key: string) {
    setPreviewKey(key);
    // Below xl the preview is under the list; bring it into view.
    if (!window.matchMedia(SIDE_BY_SIDE_QUERY).matches) {
      const reduced = window.matchMedia(
        "(prefers-reduced-motion: reduce)",
      ).matches;
      previewHeading.current?.scrollIntoView({
        behavior: reduced ? "auto" : "smooth",
        block: "start",
      });
      previewHeading.current?.focus({ preventScroll: true });
    }
  }

  async function loadOlderSaved() {
    if (savedCursor === null || older.status === "loading") return;
    olderRequest.current?.abort();
    const controller = new AbortController();
    olderRequest.current = controller;
    setOlder({ status: "loading" });
    try {
      const response = await fetch(`/api/experiments?before=${savedCursor}`, {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!response.ok) {
        setOlder({
          status: "error",
          message: `Older saved runs could not be loaded (HTTP ${response.status}).`,
        });
        return;
      }
      const result = parseOlderSaved(await response.json());
      if (!result.ok) {
        setOlder({
          status: "error",
          message: "Older saved runs were returned in an unexpected format.",
        });
        return;
      }
      setSaved((loaded) => mergeOlderSaved(loaded, result.rows));
      setSavedCursor(result.nextCursor);
      setOlder({ status: "idle" });
    } catch (error) {
      if (controller.signal.aborted) return;
      setOlder({
        status: "error",
        message:
          error instanceof Error
            ? `Older saved runs could not be loaded: ${error.message}`
            : "Older saved runs could not be loaded.",
      });
    }
  }

  const liveUnavailable = !liveLoading && live.status === "unavailable";
  // Another live page holds other rows, so it opens on its first list page.
  const otherLivePage = {
    ...runsSelectionQuery({ ...selection, page: 0 }),
    enterprise: data.enterprise,
  };
  // A cursor belongs to the filter it was read with, so it is offered only for that filter.
  const liveNext =
    !liveLoading && live.status === "ready" && live.nextCursor !== null
      ? routes.runs({
          ...otherLivePage,
          liveBefore: String(live.nextCursor),
        })
      : null;
  const savedHistoryShown =
    data.saved.source === "database" || data.saved.source === "local";
  const matchLines = [
    liveMatchLine(live, filters, liveLoading),
    savedHistoryShown
      ? savedMatchLine({
          filters,
          matched: filtered.filter((row) => row.source === "saved").length,
          loaded: saved.length,
          moreHistory: savedCursor !== null,
        })
      : null,
  ].filter((line) => line !== null);
  // Nothing in either store, as opposed to nothing matching the filters.
  const nothingRecorded =
    saved.length === 0 &&
    !liveLoading &&
    live.status === "ready" &&
    (live.counts
      ? live.counts.total === 0
      : live.rows.length === 0 &&
        sameLiveFilter(live.filter, { search: "", group: "all" }));

  const clearCompare = () => setCompareKeys([]);

  const filterBar = (
    <div
      role="search"
      aria-label="Filter runs"
      className="grid grid-cols-2 items-center gap-2 md:flex md:flex-wrap"
    >
      <div className="relative col-span-2 min-w-0 md:max-w-sm md:flex-1">
        <label htmlFor={searchId} className="sr-only">
          Search runs by ID, task, workload or model
        </label>
        <Search
          className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-ink-muted"
          aria-hidden
        />
        <input
          id={searchId}
          type="search"
          value={filters.query}
          maxLength={MAX_QUERY_LENGTH}
          onChange={(event) => update({ query: event.target.value })}
          aria-describedby={matchLines.length > 0 ? matchLinesId : undefined}
          placeholder="Search ID, task, workload or model…"
          className="glass-raised h-12 w-full rounded-2xl pr-4 pl-12 text-[15px] text-ink outline-none placeholder:text-ink-subtle focus-visible:ring-[3px] focus-visible:ring-brand/40"
        />
      </div>
      <FilterSelect
        caption
        label="Source"
        icon={Database}
        value={filters.source}
        onValueChange={(value) => isSource(value) && update({ source: value })}
        options={SOURCE_OPTIONS}
        className="w-full min-w-0 md:w-auto md:min-w-44 md:flex-none"
      />
      <FilterSelect
        caption
        label="State"
        icon={CircleCheck}
        value={filters.group}
        onValueChange={(value) => isGroup(value) && update({ group: value })}
        options={STATE_OPTIONS}
        className="w-full min-w-0 md:w-auto md:min-w-44 md:flex-none"
      />
      <FilterSelect
        caption
        label="Kind"
        icon={Boxes}
        value={filters.kind}
        onValueChange={(kind) => update({ kind })}
        options={[
          { value: "all", label: "All kinds" },
          ...filterMenu(options.kinds, filters.kind).map(menuOption),
        ]}
        className="w-full min-w-0 md:w-auto md:min-w-44 md:flex-none"
      />
      <FilterSelect
        caption
        label="Top resource"
        icon={Cpu}
        value={filters.resource}
        onValueChange={(resource) => update({ resource })}
        options={[
          { value: "all", label: "Any resource" },
          ...filterMenu(
            [
              ...options.resources,
              ...(options.unattributed ? [UNATTRIBUTED] : []),
            ],
            filters.resource,
          ).map(menuOption),
        ]}
        className="w-full min-w-0 md:w-auto md:min-w-44 md:flex-none"
      />
    </div>
  );

  const listBody =
    visible.length > 0 ? (
      <div className="fit:flex fit:min-h-0 fit:flex-1 fit:flex-col">
        <RunRowHeader />
        {/* The inset padding keeps row focus rings clear of the scroll edge. */}
        <ul
          className="space-y-1.5 fit:-mx-1 fit:min-h-0 fit:flex-1 fit:overflow-y-auto fit:px-1 fit:py-1"
          aria-label="Runs"
        >
          {visible.map((row) => (
            <RunRow
              key={row.key}
              row={row}
              previewed={row.key === previewRow?.key}
              previewId={previewId}
              onPreview={preview}
              compare={{
                checked: compareKeys.includes(row.key),
                disabled:
                  compareKeys.length >= 2 && !compareKeys.includes(row.key),
                onToggle: (key) =>
                  setCompareKeys((keys) => toggleCompare(keys, key)),
              }}
            />
          ))}
        </ul>
      </div>
    ) : (
      <div className="fit:min-h-0 fit:flex-1 fit:overflow-y-auto">
        {liveLoading && filters.source !== "saved" ? (
          <div className="space-y-2">
            <Skeleton className="h-16 w-full" label="Searching live runs" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : liveUnavailable &&
          (filters.source === "live" || saved.length === 0) ? (
          <UnavailableState
            title="Live runs unavailable"
            reason={live.status === "unavailable" ? live.reason : ""}
            action={
              <Button variant="glass" size="pill" onClick={retryLive}>
                Try again
              </Button>
            }
          />
        ) : nothingRecorded ? (
          <EmptyState
            title="No runs recorded yet"
            detail="Neither run history nor the live API returned any runs."
          />
        ) : (
          <EmptyState
            title="No runs match these filters"
            detail={noMatchDetail(live, filters, savedHistoryShown)}
            action={
              <Button
                variant="glass"
                size="pill"
                onClick={() => update(DEFAULT_FILTERS)}
              >
                Clear filters
              </Button>
            }
          />
        )}
      </div>
    );

  const listFooter = (
    <div className="shrink-0 space-y-3 border-t border-line pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <nav
          aria-label="Run list pages"
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm text-ink-muted tabular-nums">
            Page {current + 1} of {pageCount}
          </span>
          <Button
            variant="glass"
            size="pill"
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
          >
            Previous
          </Button>
          <Button
            variant="glass"
            size="pill"
            disabled={current >= pageCount - 1}
            onClick={() => setPage(current + 1)}
          >
            Next
          </Button>
        </nav>
        <div className="flex flex-wrap items-center gap-2">
          {liveBefore !== null && (
            <Button asChild variant="glass" size="pill">
              <Link href={routes.runs(otherLivePage)}>Newest live runs</Link>
            </Button>
          )}
          {liveNext && (
            <Button asChild variant="glass" size="pill">
              <Link href={liveNext}>Older live runs</Link>
            </Button>
          )}
          {savedCursor !== null && (
            <Button
              variant="glass"
              size="pill"
              disabled={older.status === "loading"}
              aria-busy={older.status === "loading"}
              onClick={() => void loadOlderSaved()}
            >
              {older.status === "loading"
                ? "Loading older saved runs…"
                : "Load older saved runs"}
            </Button>
          )}
        </div>
      </div>
      {older.status === "error" && (
        <ErrorState
          title="Older saved runs not loaded"
          detail={`${older.message} The runs already shown are unchanged.`}
          action={
            <Button
              variant="glass"
              size="pill"
              onClick={() => void loadOlderSaved()}
            >
              Try again
            </Button>
          }
        />
      )}
    </div>
  );

  // Members and enterprise-filtered admins read no saved history, so there is nothing to tick.
  const savedHistoryRead =
    data.saved.source !== "restricted" && data.saved.source !== "filtered_out";

  const allRuns = (
    // On fit screens the one grid row takes the panel height; the list and
    // the preview each scroll inside their own panel.
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(22rem,26rem)] fit:h-full fit:grid-rows-[minmax(0,1fr)] fit:items-stretch">
      <GlassPanel
        as="section"
        aria-labelledby={listHeadingId}
        className="@container flex min-w-0 flex-col gap-3 fit:min-h-0"
      >
        {/* The All runs tab names this panel visually; the heading keeps the
            landmark labelled while the row of controls saves a line. */}
        <h2 id={listHeadingId} className="sr-only">
          Run list
        </h2>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <CompareControls selected={compareRows} onClear={clearCompare} />
          <p className="min-w-[min(100%,14rem)] flex-1 text-xs text-ink-muted">
            Newest first. Select a run to preview it
            {savedHistoryRead && "; tick two saved runs to compare"}.
          </p>
        </div>
        <CompareNote selected={compareRows} hideHint />
        {listBody}
        {listFooter}
      </GlassPanel>

      <RunPreview
        row={previewRow}
        id={previewId}
        headingRef={previewHeading}
        className="scroll-mt-4 xl:sticky xl:top-4 fit:static fit:min-h-0 fit:overflow-y-auto"
      />
    </div>
  );

  const tabs: (TabbedViewTab & { id: RunsView })[] = [
    {
      id: "all",
      label: "All runs",
      badge: count(filtered.length),
      content: allRuns,
    },
    // Only saved runs can be ticked, so without saved history the tab would only tell the user
    // to tick runs that are not there.
    ...(savedHistoryRead
      ? [
          {
            id: "compare" as const,
            label: "Compare selection",
            badge: `${count(compareRows.length)} of 2`,
            content: (
              <CompareSelectionView
                selected={compareRows}
                onClear={clearCompare}
              />
            ),
          },
        ]
      : []),
  ];

  return (
    <TabbedView
      label="Run views"
      initialTab={initialView}
      tabs={tabs}
      header={
        <div className="space-y-3">
          {header}
          {data.saved.source === "local" && (
            <AlertBanner
              tone="warning"
              title="Run history is unavailable"
              detail={`Saved runs below are the latest local artifact files, not history. ${data.saved.warnings.join(" ")}`}
            />
          )}
          {data.saved.source === "database" &&
            data.saved.warnings.length > 0 && (
              <AlertBanner
                tone="warning"
                title="Some saved runs could not be read"
                detail={data.saved.warnings.join(" ")}
              />
            )}
          {liveUnavailable && (
            <AlertBanner
              tone="warning"
              title="Live runs could not be read"
              detail={liveUnavailableDetail({ ...data, live })}
            />
          )}
          {filterBar}
          <ListTopRow
            chartCount={1}
            summary={
              <StatStrip
                stacked
                label="Loaded runs matching the filters"
                items={[
                  {
                    id: "total",
                    icon: Layers,
                    value: count(summary.total),
                    label: `of ${count(rows.length)} loaded match`,
                  },
                  {
                    id: "done",
                    icon: CircleCheck,
                    tone: "success",
                    value: count(summary.done),
                    label: "done",
                  },
                  {
                    id: "attention",
                    icon: TriangleAlert,
                    tone: summary.needsAttention > 0 ? "warning" : undefined,
                    value: count(summary.needsAttention),
                    label: "need attention",
                  },
                  {
                    id: "progress",
                    icon: Loader,
                    tone: "info",
                    value: count(summary.inProgress),
                    label: "in progress",
                  },
                ]}
              />
            }
          >
            <RunsTrendPanel rows={filtered} />
          </ListTopRow>
          {matchLines.length > 0 && (
            <div
              id={matchLinesId}
              aria-live="polite"
              className="space-y-0.5 text-xs text-ink-muted"
            >
              {matchLines.map((line) => (
                <p key={line}>{line}</p>
              ))}
            </div>
          )}
        </div>
      }
    />
  );
}
