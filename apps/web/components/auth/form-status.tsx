import { TriangleAlert } from "lucide-react";
import type { AuthFormState } from "@/lib/auth-actions-core";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

/**
 * The form's error message. The live region is always in the DOM so a message added after a
 * submit is announced; the icon and text carry the meaning, not colour alone.
 */
export function FormStatus({
  id,
  state,
}: {
  id: string;
  state: AuthFormState;
}) {
  return (
    <div id={id} aria-live="polite" aria-atomic="true">
      {state.status === "error" && (
        <p
          className={cn(
            "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
            TONE_SURFACE.danger,
          )}
        >
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span className="min-w-0 [overflow-wrap:anywhere]">
            {state.message}
          </span>
        </p>
      )}
    </div>
  );
}
