"use client";

import * as React from "react";
import { Check, Copy, Link2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { LINK_VALID_DAYS } from "@/lib/admin-links";
import { formatKeyTime } from "@/lib/own-keys";
import { cn } from "@/lib/utils";
import type { RevealedLink } from "./use-revealed-link";

type CopyState = "idle" | "copied" | "failed";

const WORDING = {
  invite: {
    noun: "invite link",
    lost: "If you lose it, create a new invite.",
    risk: "Anyone who has it can create the account for this email until it expires.",
  },
  reset: {
    noun: "password reset link",
    lost: "If you lose it, issue a new reset; the new link replaces this one.",
    risk: "Anyone who has it can set a new password for this account until it expires.",
  },
} as const;

/**
 * Shows an invite or reset link once. The link carries a token that the worker stores only as
 * a hash, so it cannot be shown again. Focus moves here on mount so keyboard and screen
 * reader users reach it; the parent keys this component per link.
 */
export function LinkNotice({
  revealed,
  onDismiss,
}: {
  revealed: RevealedLink;
  onDismiss: () => void;
}) {
  const [copy, setCopy] = React.useState<CopyState>("idle");
  const regionRef = React.useRef<HTMLElement>(null);
  const headingId = React.useId();
  const words = WORDING[revealed.kind];

  React.useEffect(() => {
    regionRef.current?.focus();
  }, []);

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(revealed.link);
      setCopy("copied");
    } catch {
      // Clipboard access can be denied; the link is selectable below.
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
          <Link2 className="size-5 shrink-0" aria-hidden />
          <span className="[overflow-wrap:anywhere]">
            Copy the {words.noun} for {revealed.email} now
          </span>
        </h3>
        <Button
          type="button"
          variant="ghost"
          size="icon-round"
          onClick={onDismiss}
          aria-label="Dismiss and hide the link"
        >
          <X aria-hidden />
        </Button>
      </div>
      <p className="text-sm font-medium text-ink">
        This is the only time this link is shown. AgentWatch does not email it
        and keeps only a hash of its token, so it cannot be shown again, even
        after a refresh. {words.risk} {words.lost}
      </p>
      <p className="text-sm text-ink">
        Valid for {LINK_VALID_DAYS} days: it expires{" "}
        <time dateTime={revealed.expiresAt}>
          {formatKeyTime(revealed.expiresAt)}
        </time>
        . Send it over a channel you trust.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-stretch">
        <code
          data-testid="revealed-link"
          className="glass-inset min-w-0 flex-1 rounded-xl px-3.5 py-3 font-mono text-sm break-all text-ink select-all"
        >
          {revealed.link}
        </code>
        <Button
          type="button"
          variant="glass"
          size="pill"
          onClick={copyLink}
          className="shrink-0"
        >
          {copy === "copied" ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copy === "copied" ? "Copied" : "Copy link"}
        </Button>
      </div>
      <p
        aria-live="polite"
        className={cn("text-sm text-ink", copy === "idle" && "sr-only")}
      >
        {copy === "copied" && "Link copied to the clipboard."}
        {copy === "failed" &&
          "Copy failed. Select the link above and copy it by hand."}
      </p>
      <Button type="button" variant="glass" size="pill" onClick={onDismiss}>
        I have copied the link
      </Button>
    </section>
  );
}
