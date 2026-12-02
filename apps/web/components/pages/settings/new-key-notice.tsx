"use client";

import * as React from "react";
import { Check, Copy, KeyRound, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

/** What the create action returned once; held in the manager's state until dismissed. */
export type RevealedKey = {
  name: string;
  visiblePrefix: string;
  token: string;
};

type CopyState = "idle" | "copied" | "failed";

/**
 * Shows a new key's token once. The token lives only in the caller's component state: it is
 * not in the URL, storage or the server-rendered page, so closing this notice or refreshing
 * the page loses it for good. Focus moves here so keyboard and screen reader users reach it.
 */
export function NewKeyNotice({
  revealed,
  onDismiss,
}: {
  revealed: RevealedKey;
  onDismiss: () => void;
}) {
  const [copy, setCopy] = React.useState<CopyState>("idle");
  const regionRef = React.useRef<HTMLElement>(null);
  const headingId = React.useId();

  React.useEffect(() => {
    regionRef.current?.focus();
  }, []);

  async function copyToken() {
    try {
      await navigator.clipboard.writeText(revealed.token);
      setCopy("copied");
    } catch {
      // Clipboard access can be denied; the token is selectable below.
      setCopy("failed");
    }
  }

  return (
    <section
      ref={regionRef}
      tabIndex={-1}
      aria-labelledby={headingId}
      className={cn(
        "space-y-3 rounded-xl border p-4 outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
        TONE_SURFACE.warning,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <h3
          id={headingId}
          className="flex min-w-0 items-center gap-2 text-base font-semibold text-ink"
        >
          <KeyRound className="size-5 shrink-0" aria-hidden />
          <span className="[overflow-wrap:anywhere]">
            Copy the key for {"“"}
            {revealed.name}
            {"”"} now
          </span>
        </h3>
        <Button
          type="button"
          variant="ghost"
          size="icon-round"
          onClick={onDismiss}
          aria-label="Dismiss and hide the key"
        >
          <X aria-hidden />
        </Button>
      </div>
      <p className="text-sm font-medium text-ink">
        This is the only time this key is shown. AgentWatch keeps only its
        prefix ({revealed.visiblePrefix}), so it cannot be shown again, even
        after a refresh. If you lose it, revoke this key and create a new one.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-stretch">
        <code
          data-testid="new-key-token"
          className="glass-inset min-w-0 flex-1 rounded-xl px-3.5 py-3 font-mono text-sm break-all text-ink select-all"
        >
          {revealed.token}
        </code>
        <Button
          type="button"
          variant="glass"
          size="pill"
          onClick={copyToken}
          className="shrink-0"
        >
          {copy === "copied" ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copy === "copied" ? "Copied" : "Copy key"}
        </Button>
      </div>
      <p
        aria-live="polite"
        className={cn("text-sm text-ink", copy === "idle" && "sr-only")}
      >
        {copy === "copied" && "Key copied to the clipboard."}
        {copy === "failed" &&
          "Copy failed. Select the key above and copy it by hand."}
      </p>
      <Button type="button" variant="glass" size="pill" onClick={onDismiss}>
        I have saved the key
      </Button>
    </section>
  );
}
