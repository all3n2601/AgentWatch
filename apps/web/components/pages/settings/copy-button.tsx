"use client";

import * as React from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

const COPIED_FEEDBACK_MS = 1600;

type CopyState = "idle" | "copied" | "failed";

/**
 * Copies `value` to the clipboard. `what` names it ("the pip install command"); it is read out
 * after the visible verb, so the accessible name ("Copy the pip install command", then "Copied
 * the pip install command") starts with the visible text and several buttons stay distinguishable.
 * A denied clipboard is reported, not hidden: every value copied here is also shown as
 * selectable text next to its button.
 */
export function CopyButton({ value, what }: { value: string; what: string }) {
  const [state, setState] = React.useState<CopyState>("idle");

  React.useEffect(() => {
    if (state === "idle") return;
    const timer = window.setTimeout(() => setState("idle"), COPIED_FEEDBACK_MS);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <>
      <Button
        type="button"
        variant="glass"
        size="pill"
        onClick={copy}
        className="shrink-0"
      >
        {state === "copied" ? <Check aria-hidden /> : <Copy aria-hidden />}
        <span aria-hidden>
          {state === "copied"
            ? "Copied"
            : state === "failed"
              ? "Copy failed"
              : "Copy"}
        </span>
        <span className="sr-only">
          {state === "copied"
            ? "Copied"
            : state === "failed"
              ? "Copy failed:"
              : "Copy"}{" "}
          {what}
        </span>
      </Button>
      <span className="sr-only" role="status" aria-live="polite">
        {state === "copied"
          ? "Copied to the clipboard."
          : state === "failed"
            ? "Copy failed. Select the text and copy it by hand."
            : ""}
      </span>
    </>
  );
}
