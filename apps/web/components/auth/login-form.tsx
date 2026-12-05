"use client";

import * as React from "react";
import { AuthField } from "@/components/auth/auth-field";
import { FormStatus } from "@/components/auth/form-status";
import { PasswordField } from "@/components/auth/password-field";
import { Button } from "@/components/ui/button";
import { loginAction } from "@/lib/auth-actions";
import type { AuthFormState } from "@/lib/auth-actions-core";

const IDLE: AuthFormState = { status: "idle" };

export function LoginForm({ next }: { next: string }) {
  const [state, formAction, pending] = React.useActionState(loginAction, IDLE);
  const statusId = React.useId();
  const field = state.status === "error" ? state.field : undefined;
  // A rejected sign-in marks both fields, since the worker does not say which was wrong.
  const credentialsRejected = field === "credentials";
  return (
    <form action={formAction} className="space-y-4">
      <input type="hidden" name="next" value={next} />
      <AuthField
        id="email"
        name="email"
        type="email"
        label="Email"
        autoComplete="username"
        inputMode="email"
        autoCapitalize="none"
        spellCheck={false}
        required
        defaultValue={state.status === "error" ? (state.email ?? "") : ""}
        aria-invalid={field === "email" || credentialsRejected || undefined}
        aria-describedby={
          field === "email" || credentialsRejected ? statusId : undefined
        }
      />
      <PasswordField
        id="password"
        name="password"
        label="Password"
        autoComplete="current-password"
        invalid={field === "password" || credentialsRejected}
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
        {pending ? "Signing in" : "Sign in"}
      </Button>
    </form>
  );
}
