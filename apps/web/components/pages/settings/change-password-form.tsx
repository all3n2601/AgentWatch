"use client";

import * as React from "react";
import { CircleCheck, TriangleAlert } from "lucide-react";
import { PasswordField } from "@/components/auth/password-field";
import { Button } from "@/components/ui/button";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { changePasswordAction } from "@/lib/account-actions";
import type { ChangePasswordState } from "@/lib/account-actions-core";
import { MIN_NEW_PASSWORD_LENGTH } from "@/lib/auth-actions-core";
import { cn } from "@/lib/utils";

const IDLE: ChangePasswordState = { status: "idle" };

/**
 * Change the signed-in user's own password: current password, new password and confirmation.
 * The worker keeps this session and signs the user out everywhere else. Passwords stay in the
 * uncontrolled inputs (React resets the form after each submission) and never enter state.
 * Self-contained, so any signed-in account page can place it.
 */
export function ChangePasswordForm() {
  const [state, formAction, pending] = React.useActionState(
    changePasswordAction,
    IDLE,
  );
  const headingId = React.useId();
  const statusId = React.useId();
  const field = state.status === "error" ? state.field : undefined;
  return (
    <section aria-labelledby={headingId} className="mt-6 space-y-3">
      <div className="space-y-1">
        <h3 id={headingId} className="text-base font-semibold text-ink">
          Change password
        </h3>
        <p className="text-sm text-ink-muted">
          Your other sessions are signed out; you stay signed in here. SDK keys
          keep working.
        </p>
      </div>
      <form action={formAction} className="max-w-md space-y-4">
        <PasswordField
          id="current-password"
          name="currentPassword"
          label="Current password"
          autoComplete="current-password"
          invalid={field === "currentPassword"}
          describedBy={statusId}
        />
        <PasswordField
          id="new-password"
          name="newPassword"
          label="New password"
          autoComplete="new-password"
          hint={`At least ${MIN_NEW_PASSWORD_LENGTH} characters.`}
          invalid={field === "newPassword"}
          describedBy={statusId}
        />
        <PasswordField
          id="confirm-new-password"
          name="confirmPassword"
          label="Confirm new password"
          autoComplete="new-password"
          invalid={field === "confirmPassword"}
          describedBy={statusId}
        />
        <div id={statusId} aria-live="polite" aria-atomic="true">
          {state.status !== "idle" && (
            <p
              className={cn(
                "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
                TONE_SURFACE[state.status === "changed" ? "success" : "danger"],
              )}
            >
              {state.status === "changed" ? (
                <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
              ) : (
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              )}
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {state.message}
              </span>
            </p>
          )}
        </div>
        <Button
          type="submit"
          variant="brand"
          size="pill"
          disabled={pending}
          aria-busy={pending}
        >
          {pending ? "Changing password" : "Change password"}
        </Button>
      </form>
    </section>
  );
}
