"use client";

import * as React from "react";
import { CircleCheck, PauseCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { setEnterpriseStatusAction } from "@/lib/admin-actions";
import { AdminAlert } from "./admin-alert";
import { ConfirmSheet } from "./confirm-sheet";
import { StatusLine } from "./status-line";
import { useConfirmFlow } from "./use-confirm-flow";

/**
 * An enterprise's status. Suspending asks for confirmation because it refuses every member
 * session and SDK key of the enterprise; reactivating is one click.
 */
export function StatusControl({
  enterpriseId,
  name,
  status,
  compact = false,
}: {
  enterpriseId: string;
  name: string;
  status: "active" | "suspended";
  /** The badge and the button only; the sentence is kept for screen readers. */
  compact?: boolean;
}) {
  const flow = useConfirmFlow<true>();
  const [busy, startReactivate] = React.useTransition();
  const [failure, setFailure] = React.useState<string | null>(null);
  const suspended = status === "suspended";

  function reactivate() {
    setFailure(null);
    flow.announce(null);
    startReactivate(async () => {
      const result = await setEnterpriseStatusAction(enterpriseId, "active");
      if (result.status === "ok") flow.announce(result.message);
      else setFailure(result.message);
    });
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {suspended ? (
          <StatusBadge label="Suspended" tone="warning" icon={PauseCircle} />
        ) : (
          <StatusBadge label="Active" tone="success" icon={CircleCheck} />
        )}
        <p
          className={
            compact ? "sr-only" : "min-w-0 flex-1 text-sm text-ink-muted"
          }
        >
          {suspended
            ? "Members cannot sign in and SDK keys are refused. Recorded runs are kept."
            : "Members can sign in and SDK keys are accepted."}
        </p>
        {suspended ? (
          <Button
            type="button"
            variant="brand"
            size="pill"
            disabled={busy}
            aria-busy={busy}
            onClick={reactivate}
          >
            {busy ? "Reactivating" : "Reactivate enterprise"}
          </Button>
        ) : (
          <Button
            type="button"
            variant="glass"
            size="pill"
            onClick={(event) => flow.ask(true, event.currentTarget)}
          >
            Suspend enterprise
          </Button>
        )}
      </div>
      <StatusLine notice={flow.notice} statusRef={flow.statusRef} />
      {failure && <AdminAlert role="alert">{failure}</AdminAlert>}
      <ConfirmSheet
        open={flow.open}
        title={`Suspend “${name}”?`}
        description={
          <>
            Every member of this enterprise is refused as soon as it is
            suspended, and its SDK keys stop being accepted, so running SDKs
            lose their connection. Recorded runs and users are kept, and you can
            reactivate the enterprise at any time.
          </>
        }
        confirmLabel="Suspend enterprise"
        pendingLabel="Suspending"
        run={() => setEnterpriseStatusAction(enterpriseId, "suspended")}
        onSuccess={(result) => {
          setFailure(null);
          flow.succeed(result.message ?? "The enterprise is suspended.");
        }}
        onClose={flow.close}
        onCloseFocus={flow.onCloseFocus}
      />
    </div>
  );
}
