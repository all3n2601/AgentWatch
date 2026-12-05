"use client";

import * as React from "react";
import { flushSync } from "react-dom";

/** A one-time invite or reset link, held in component state only until dismissed. */
export type RevealedLink = {
  kind: "invite" | "reset";
  link: string;
  email: string;
  /** ISO time from the worker after which the link no longer works. */
  expiresAt: string;
};

/** A shown link plus its place in the order links were shown in this page visit. */
export type ShownLink = RevealedLink & { sequence: number };

/**
 * Holds the link a platform admin has just created. The token is in React state only: not in
 * the URL, storage or the server-rendered page, so dismissing it, refreshing or leaving loses
 * it for good. `sequence` is the notice's React key, so a second link shown while the first
 * is open gets a fresh notice (copy state resets and focus moves to it).
 */
export function useRevealedLink() {
  const [revealed, setRevealed] = React.useState<ShownLink | null>(null);
  const shownCount = React.useRef(0);

  // A one-time secret must not outlive the page. `pagehide` runs as the page enters the
  // back-forward cache; `flushSync` clears the rendered token before the page is frozen.
  // `pageshow` with `persisted` covers a restore from the cache that did not see `pagehide`.
  React.useEffect(() => {
    const forget = () => flushSync(() => setRevealed(null));
    const forgetIfRestored = (event: PageTransitionEvent) => {
      if (event.persisted) forget();
    };
    window.addEventListener("pagehide", forget);
    window.addEventListener("pageshow", forgetIfRestored);
    return () => {
      window.removeEventListener("pagehide", forget);
      window.removeEventListener("pageshow", forgetIfRestored);
    };
  }, []);

  return {
    revealed,
    show(link: RevealedLink) {
      shownCount.current += 1;
      setRevealed({ ...link, sequence: shownCount.current });
    },
    dismiss() {
      setRevealed(null);
    },
  };
}
