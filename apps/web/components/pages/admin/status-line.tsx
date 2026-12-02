import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * The live region that announces the result of an action. It is focusable (`tabIndex -1`) so
 * focus can land here after a confirmed action removes the button that opened its sheet.
 */
export function StatusLine({
  notice,
  statusRef,
}: {
  notice: string | null;
  statusRef: React.Ref<HTMLParagraphElement>;
}) {
  return (
    <p
      ref={statusRef}
      tabIndex={-1}
      role="status"
      aria-live="polite"
      className={cn(
        "min-h-5 text-sm text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
        !notice && "sr-only",
      )}
    >
      {notice}
    </p>
  );
}
