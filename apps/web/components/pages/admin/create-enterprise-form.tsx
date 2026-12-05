"use client";

import * as React from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { AuthField } from "@/components/auth/auth-field";
import { Button } from "@/components/ui/button";
import { createEnterpriseAction } from "@/lib/admin-actions";
import {
  ENTERPRISE_NAME_MAX_LENGTH,
  ENTERPRISE_SLUG_HINT,
  type CreateEnterpriseState,
} from "@/lib/admin-actions-core";
import { routes } from "@/lib/routes";
import { AdminAlert } from "./admin-alert";

const IDLE: CreateEnterpriseState = { status: "idle" };

/** Creates an enterprise (name and slug). The new enterprise appears in the list above. */
export function CreateEnterpriseForm() {
  const [state, formAction, pending] = React.useActionState(
    async (
      previous: CreateEnterpriseState,
      form: FormData,
    ): Promise<CreateEnterpriseState> => createEnterpriseAction(previous, form),
    IDLE,
  );
  const messageId = React.useId();
  const error = state.status === "error" ? state : null;
  return (
    <form action={formAction} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <AuthField
          id="enterprise-name"
          label="Name"
          name="name"
          required
          maxLength={ENTERPRISE_NAME_MAX_LENGTH}
          autoComplete="off"
          placeholder="Acme Research"
          defaultValue={error?.name ?? ""}
          aria-invalid={error?.field === "name" || undefined}
          aria-describedby={error ? messageId : undefined}
        />
        <AuthField
          id="enterprise-slug"
          label="Slug"
          name="slug"
          required
          maxLength={39}
          autoComplete="off"
          spellCheck={false}
          autoCapitalize="none"
          placeholder="acme-research"
          defaultValue={error?.slug ?? ""}
          aria-invalid={error?.field === "slug" || undefined}
          aria-describedby={`enterprise-slug-hint${error ? ` ${messageId}` : ""}`}
          hint={`A short unique name for URLs and filters. ${ENTERPRISE_SLUG_HINT}`}
          hintId="enterprise-slug-hint"
        />
      </div>
      <Button
        type="submit"
        variant="brand"
        size="pill"
        disabled={pending}
        aria-busy={pending}
      >
        <Plus aria-hidden />
        {pending ? "Creating" : "Create enterprise"}
      </Button>
      <div aria-live="polite" aria-atomic="true">
        {error && <AdminAlert id={messageId}>{error.message}</AdminAlert>}
        {state.status === "ok" && (
          <AdminAlert tone="success">
            {state.message}{" "}
            <Link
              href={routes.adminEnterprise(state.enterpriseId)}
              className="font-medium underline underline-offset-2"
            >
              Open it to invite its first member
            </Link>
            .
          </AdminAlert>
        )}
      </div>
    </form>
  );
}
