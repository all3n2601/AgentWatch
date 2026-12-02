"use client";

import * as React from "react";
import { Ban, CircleCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { UserRow } from "@/lib/admin-data";
import {
  createPasswordResetAction,
  setUserStatusAction,
} from "@/lib/admin-actions";
import { formatKeyTime } from "@/lib/own-keys";
import { AdminAlert } from "./admin-alert";
import { ConfirmSheet } from "./confirm-sheet";
import { LinkNotice } from "./link-notice";
import { StatusLine } from "./status-line";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "./table-region";
import { useConfirmFlow } from "./use-confirm-flow";
import { useRevealedLink } from "./use-revealed-link";

type Pending = { user: UserRow; action: "deactivate" | "reset" };

const ROLE_LABEL: Record<UserRow["role"], string> = {
  platform_admin: "Platform admin",
  enterprise_member: "Member",
};

/**
 * The enterprise's users. Deactivating and issuing a password reset ask for confirmation;
 * reactivating is one click. A reset link is shown once in a notice below the table.
 */
export function UserTable({ users }: { users: readonly UserRow[] }) {
  const flow = useConfirmFlow<Pending>();
  const links = useRevealedLink();
  const [busy, startReactivate] = React.useTransition();
  const [failure, setFailure] = React.useState<string | null>(null);

  if (users.length === 0)
    return (
      <p className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted">
        No users yet
        <span className="mt-1 block">
          Invite someone with the form above; they appear here once they accept.
        </span>
      </p>
    );

  function reactivate(user: UserRow) {
    setFailure(null);
    flow.announce(null);
    startReactivate(async () => {
      const result = await setUserStatusAction(user.userId, "active");
      if (result.status === "ok") flow.announce(result.message);
      else setFailure(result.message);
    });
  }

  const target = flow.target;
  const resetting = target?.action === "reset";

  return (
    <div className="space-y-3">
      <StatusLine notice={flow.notice} statusRef={flow.statusRef} />
      {failure && <AdminAlert role="alert">{failure}</AdminAlert>}
      <TableRegion label="Users table" caption="Users of this enterprise">
        <thead>
          <tr>
            <th scope="col">Email and actions</th>
            <th scope="col">Status</th>
            <th scope="col">Role</th>
            <th scope="col">Created</th>
          </tr>
        </thead>
        <tbody>
          {users.map((user) => {
            const active = user.status === "active";
            return (
              <tr key={user.userId} data-status={user.status}>
                <RowHeader className={active ? undefined : "text-ink-muted"}>
                  {user.email}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {active ? (
                      <>
                        <Button
                          type="button"
                          variant="glass"
                          size="pill"
                          aria-label={`Deactivate ${user.email}`}
                          onClick={(event) =>
                            flow.ask(
                              { user, action: "deactivate" },
                              event.currentTarget,
                            )
                          }
                        >
                          Deactivate
                        </Button>
                        <Button
                          type="button"
                          variant="glass"
                          size="pill"
                          aria-label={`Issue a password reset for ${user.email}`}
                          onClick={(event) =>
                            flow.ask(
                              { user, action: "reset" },
                              event.currentTarget,
                            )
                          }
                        >
                          Reset password
                        </Button>
                      </>
                    ) : (
                      <Button
                        type="button"
                        variant="glass"
                        size="pill"
                        disabled={busy}
                        aria-busy={busy}
                        aria-label={`Reactivate ${user.email}`}
                        onClick={() => reactivate(user)}
                      >
                        {busy ? "Reactivating" : "Reactivate"}
                      </Button>
                    )}
                  </div>
                </RowHeader>
                <td className={CELL_CLASS}>
                  {active ? (
                    <StatusBadge
                      label="Active"
                      tone="success"
                      icon={CircleCheck}
                    />
                  ) : (
                    <StatusBadge label="Deactivated" tone="danger" icon={Ban} />
                  )}
                </td>
                <td className={CELL_CLASS}>{ROLE_LABEL[user.role]}</td>
                <td className={WRAP_CELL_CLASS}>
                  <time dateTime={user.createdAt}>
                    {formatKeyTime(user.createdAt)}
                  </time>
                </td>
              </tr>
            );
          })}
        </tbody>
      </TableRegion>
      {links.revealed?.kind === "reset" && (
        <LinkNotice
          key={links.revealed.sequence}
          revealed={links.revealed}
          onDismiss={() => {
            links.dismiss();
            flow.statusRef.current?.focus();
          }}
        />
      )}
      <ConfirmSheet
        open={flow.open}
        destructive={!resetting}
        title={
          resetting
            ? `Issue a password reset for “${target?.user.email}”?`
            : `Deactivate “${target?.user.email}”?`
        }
        description={
          resetting ? (
            <>
              This creates a one-time link that lets the user set a new
              password. It is shown to you once and is not emailed. Any earlier
              unused reset for this user stops working, and when the user uses
              it all of their existing sessions end.
            </>
          ) : (
            <>
              The user is signed out everywhere and cannot sign in until you
              reactivate them. Their SDK keys keep working; revoke those
              separately if needed. You cannot deactivate your own account.
            </>
          )
        }
        confirmLabel={resetting ? "Issue reset link" : "Deactivate user"}
        pendingLabel={resetting ? "Issuing" : "Deactivating"}
        run={async () => {
          if (!target) throw new Error("No user is selected.");
          return target.action === "reset"
            ? createPasswordResetAction(target.user.userId)
            : setUserStatusAction(target.user.userId, "deactivated");
        }}
        onSuccess={(result) => {
          if ("link" in result) {
            // The reset notice takes focus itself when it mounts.
            flow.handOffFocus();
            setFailure(null);
            links.show({
              kind: "reset",
              link: result.link,
              email: result.email,
              expiresAt: result.expiresAt,
            });
          } else if (result.message) {
            setFailure(null);
            flow.succeed(result.message);
          }
        }}
        onClose={flow.close}
        onCloseFocus={flow.onCloseFocus}
      />
    </div>
  );
}
