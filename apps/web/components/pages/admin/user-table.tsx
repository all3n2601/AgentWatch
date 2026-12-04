"use client";

import * as React from "react";
import { Ban, CircleCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { UserRow } from "@/lib/admin-data";
import {
  createPasswordResetAction,
  revokeUserSessionsAction,
  setUserStatusAction,
} from "@/lib/admin-actions";
import { formatKeyTime } from "@/lib/own-keys";
import { revokeKeysChoice } from "@/lib/revoke-keys-choice";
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
 * The enterprise's users. Deactivating (revoking the SDK keys the user created only when the
 * admin ticks it, with their number shown) and the reset dialog (issue a reset link, or sign the user out everywhere now) ask for
 * confirmation; reactivating is one click. A reset link is shown once in a notice below the
 * table.
 */
export function UserTable({ users }: { users: readonly UserRow[] }) {
  const flow = useConfirmFlow<Pending>();
  const links = useRevealedLink();
  const [busy, startReactivate] = React.useTransition();
  const [failure, setFailure] = React.useState<string | null>(null);
  // Unticked by default: keys belong to the enterprise and may feed production pipelines, and
  // reactivating the user does not bring a revoked key back.
  const [revokeKeys, setRevokeKeys] = React.useState(false);
  const revokeHintId = React.useId();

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
  const keyChoice = revokeKeysChoice(target?.user.activeKeysCreated ?? null);

  return (
    <div className="space-y-3">
      <StatusLine notice={flow.notice} statusRef={flow.statusRef} />
      {failure && <AdminAlert role="alert">{failure}</AdminAlert>}
      <TableRegion label="Users table" caption="Users of this enterprise">
        <thead>
          <tr>
            <th scope="col">Email</th>
            <th scope="col">Status</th>
            <th scope="col">Role</th>
            <th scope="col">Created</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {users.map((user) => {
            const active = user.status === "active";
            return (
              <tr key={user.userId} data-status={user.status}>
                <RowHeader className={active ? undefined : "text-ink-muted"}>
                  {user.email}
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
                <td className={CELL_CLASS}>
                  <div className="flex items-center gap-2">
                    {active ? (
                      <>
                        <Button
                          type="button"
                          variant="glass"
                          size="pill"
                          aria-label={`Deactivate ${user.email}`}
                          onClick={(event) => {
                            // Each deactivation starts with the option unticked.
                            setRevokeKeys(false);
                            flow.ask(
                              { user, action: "deactivate" },
                              event.currentTarget,
                            );
                          }}
                        >
                          Deactivate
                        </Button>
                        <Button
                          type="button"
                          variant="glass"
                          size="pill"
                          aria-label={`Reset password for ${user.email}`}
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
            ? `Reset password for “${target?.user.email}”?`
            : `Deactivate “${target?.user.email}”?`
        }
        description={
          resetting ? (
            <>
              Issue reset link creates a one-time link that lets the user set a
              new password. It is shown to you once and is not emailed. Any
              earlier unused reset for this user stops working. Until the user
              uses the link, their sessions and current password keep working.
              Sign out everywhere now ends all of their sessions immediately;
              their current password still signs in until a reset link is used.
            </>
          ) : (
            <>
              The user is signed out everywhere and cannot sign in until you
              reactivate them. You cannot deactivate your own account.
            </>
          )
        }
        confirmLabel={resetting ? "Issue reset link" : "Deactivate user"}
        pendingLabel={resetting ? "Issuing" : "Deactivating"}
        run={async () => {
          if (!target) throw new Error("No user is selected.");
          return target.action === "reset"
            ? createPasswordResetAction(target.user.userId)
            : setUserStatusAction(
                target.user.userId,
                "deactivated",
                keyChoice.offered && revokeKeys,
              );
        }}
        alternate={
          resetting
            ? {
                label: "Sign out everywhere now",
                pendingLabel: "Signing out",
                run: async () => {
                  if (!target) throw new Error("No user is selected.");
                  return revokeUserSessionsAction(target.user.userId);
                },
              }
            : undefined
        }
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
      >
        {!resetting &&
          (keyChoice.offered ? (
            <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl py-2.5 text-sm font-medium text-ink has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-brand/40">
              <input
                type="checkbox"
                className="mt-0.5 size-5 shrink-0 accent-brand-strong outline-none"
                checked={revokeKeys}
                onChange={(event) => setRevokeKeys(event.target.checked)}
                aria-describedby={revokeHintId}
              />
              <span className="min-w-0">
                {keyChoice.label}
                <span
                  id={revokeHintId}
                  className="mt-1 block text-xs font-normal text-ink-muted"
                >
                  Unticked, the keys this user created keep working. Ticked,
                  they are revoked and stay revoked if you reactivate the user.
                  Keys belong to the enterprise, so keys other members created
                  keep working either way.
                </span>
              </span>
            </label>
          ) : (
            <p className="py-2.5 text-sm text-ink-muted">{keyChoice.text}</p>
          ))}
      </ConfirmSheet>
    </div>
  );
}
