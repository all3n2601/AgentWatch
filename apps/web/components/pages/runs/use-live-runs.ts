"use client";

import * as React from "react";
import { createLiveApi, LIVE_API_TIMEOUT_MS } from "@/lib/live-api";
import {
  readLivePage,
  sameLiveFilter,
  type LiveListFilter,
  type LiveRunsResult,
} from "@/lib/runs-live-list";

/** Typing pauses this long before the worker is asked, so one search is one request. */
export const LIVE_SEARCH_DEBOUNCE_MS = 300;
/** Leaves room for the route's own wait on the live API before the browser gives up. */
const BROWSER_TIMEOUT_MS = LIVE_API_TIMEOUT_MS + 2_000;

type Shown = {
  result: LiveRunsResult;
  /** The cursor the shown page was read at; null for the newest page. */
  before: number | null;
  /** Which retry produced it, so Try again reads the same filter once more. */
  attempt: number;
};

/**
 * The live page for the wanted filter. The server renders the page the URL names; when the
 * viewer changes the search or State filter, the newest page under the new filter is read
 * from `/api/live/runs` (the worker filters the whole history). A newer request aborts an
 * older one, so a slow response for an earlier filter never replaces a later one. While the
 * shown page belongs to another filter, `loading` is true and its rows must not be listed.
 */
export function useLiveRuns({
  initial,
  initialBefore,
  wanted,
  enterprise,
}: {
  initial: LiveRunsResult;
  initialBefore: number | null;
  wanted: LiveListFilter;
  /** A platform admin's enterprise filter, kept on every request. */
  enterprise?: string;
}) {
  const [shown, setShown] = React.useState<Shown>({
    result: initial,
    before: initialBefore,
    attempt: 0,
  });
  const [attempt, setAttempt] = React.useState(0);
  const filterChanged = !sameLiveFilter(shown.result.filter, wanted);
  const loading = filterChanged || shown.attempt !== attempt;
  // A changed filter starts again from the newest page; a retry rereads the shown page.
  const before = filterChanged ? null : shown.before;
  const { search, group } = wanted;

  React.useEffect(() => {
    if (!loading) return;
    const controller = new AbortController();
    const api = createLiveApi("/api/live/runs", {
      timeoutMs: BROWSER_TIMEOUT_MS,
      enterprise,
    });
    // A retry is a deliberate click and is sent at once; typing waits for a pause.
    const delay = filterChanged ? LIVE_SEARCH_DEBOUNCE_MS : 0;
    const timer = window.setTimeout(() => {
      void readLivePage(
        api.runPage,
        { search, group },
        before ?? undefined,
        controller.signal,
      ).then((result) => {
        if (!controller.signal.aborted) setShown({ result, before, attempt });
      });
    }, delay);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [loading, filterChanged, search, group, before, attempt, enterprise]);

  return {
    live: shown.result,
    before: shown.before,
    loading,
    retry: () => setAttempt((value) => value + 1),
  };
}
