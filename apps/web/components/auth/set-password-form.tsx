"use client";

import * as React from "react";
import { FormStatus } from "@/components/auth/form-status";
import { PasswordField } from "@/components/auth/password-field";
import { Button } from "@/components/ui/button";
import {
  MIN_NEW_PASSWORD_LENGTH,
  type AuthFormState,
} from "@/lib/auth-actions-core";

const IDLE: AuthFormState = { status: "idle" };

/**
 * New-password form for the invite and reset pages. The link's token is passed as `children`
 * (a hidden input rendered by the server page), so it is never a prop of this component.
 */
export function SetPasswordForm({
  action,
  submitLabel,
  pendingLabel,
  children,
}: {
  action: (previous: AuthFormState, form: FormData) => Promise<AuthFormState>;
  submitLabel: string;
  pendingLabel: string;
  children: React.ReactNode;
}) {
  const [state, formAction, pending] = React.useActionState(action, IDLE);
  const statusId = React.useId();
  const field = state.status === "error" ? state.field : undefined;
  return (
    <form action={formAction} className="space-y-4">
      {children}
      <PasswordField
        id="password"
        name="password"
        label="New password"
        autoComplete="new-password"
        hint={`At least ${MIN_NEW_PASSWORD_LENGTH} characters.`}
        invalid={field === "password"}
        describedBy={statusId}
      />
      <PasswordField
        id="confirm-password"
        name="confirmPassword"
        label="Confirm new password"
        autoComplete="new-password"
        invalid={field === "confirmPassword"}
        describedBy={statusId}
      />
      <FormStatus id={statusId} state={state} />
      <Button
        type="submit"
        variant="brand"
        size="pill"
        disabled={pending}
        className="w-full"
      >
        {pending ? pendingLabel : submitLabel}
      </Button>
    </form>
  );
}
