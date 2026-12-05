"use client";

import * as React from "react";
import { UserPlus } from "lucide-react";
import { AuthField } from "@/components/auth/auth-field";
import { Button } from "@/components/ui/button";
import { createInviteAction } from "@/lib/admin-actions";
import {
  INVITE_EMAIL_MAX_LENGTH,
  type InviteState,
} from "@/lib/admin-actions-core";
import { AdminAlert } from "./admin-alert";
import { LinkNotice } from "./link-notice";
import { useRevealedLink, type RevealedLink } from "./use-revealed-link";

/** The form state without a link: the link is held separately so it can be dismissed. */
type FormState = Exclude<InviteState, { status: "ok" }>;
const IDLE: FormState = { status: "idle" };

function InviteFields({
  enterpriseId,
  onCreated,
  emailRef,
}: {
  enterpriseId: string;
  onCreated: (link: RevealedLink) => void;
  emailRef: React.Ref<HTMLInputElement>;
}) {
  const [state, formAction, pending] = React.useActionState<
    FormState,
    FormData
  >(async (previous, form): Promise<FormState> => {
    const result = await createInviteAction(enterpriseId, previous, form);
    if (result.status === "ok") {
      onCreated({
        kind: "invite",
        link: result.link,
        email: result.email,
        expiresAt: result.expiresAt,
      });
      // The link is handed to the caller and not kept in this form's state.
      return IDLE;
    }
    return result;
  }, IDLE);
  const messageId = React.useId();
  const emailInvalid = state.status === "error" && state.field === "email";
  return (
    <form action={formAction} className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <AuthField
            ref={emailRef}
            id="invite-email"
            label="Invitee's email"
            name="email"
            type="email"
            required
            maxLength={INVITE_EMAIL_MAX_LENGTH}
            autoComplete="off"
            spellCheck={false}
            placeholder="name@company.com"
            defaultValue={state.status === "error" ? (state.email ?? "") : ""}
            aria-invalid={emailInvalid || undefined}
            aria-describedby={`invite-email-hint${state.status === "error" ? ` ${messageId}` : ""}`}
            hint="The invite creates a member account in this enterprise. AgentWatch does not email it: you copy the link and send it yourself."
            hintId="invite-email-hint"
          />
        </div>
        <Button
          type="submit"
          variant="brand"
          size="pill"
          disabled={pending}
          aria-busy={pending}
          className="shrink-0 sm:mt-6"
        >
          <UserPlus aria-hidden />
          {pending ? "Creating" : "Create invite"}
        </Button>
      </div>
      <div aria-live="polite" aria-atomic="true">
        {state.status === "error" && (
          <AdminAlert id={messageId}>{state.message}</AdminAlert>
        )}
      </div>
    </form>
  );
}

/**
 * Invites a member to this page's enterprise: the enterprise and the member role are fixed
 * by the page and the action, not by the form. The invite link is shown once below the form.
 */
export function InviteForm({
  enterpriseId,
  enterpriseName,
  suspended,
}: {
  enterpriseId: string;
  enterpriseName: string;
  suspended: boolean;
}) {
  const links = useRevealedLink();
  const emailRef = React.useRef<HTMLInputElement>(null);
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">
        Role: <strong className="text-ink">Enterprise member</strong> ·
        Enterprise:{" "}
        <strong className="text-ink [overflow-wrap:anywhere]">
          {enterpriseName}
        </strong>
      </p>
      {suspended && (
        <AdminAlert tone="warning">
          This enterprise is suspended, so the worker will refuse a new invite
          until you reactivate it.
        </AdminAlert>
      )}
      <InviteFields
        enterpriseId={enterpriseId}
        onCreated={links.show}
        emailRef={emailRef}
      />
      {links.revealed?.kind === "invite" && (
        <LinkNotice
          key={links.revealed.sequence}
          revealed={links.revealed}
          onDismiss={() => {
            links.dismiss();
            emailRef.current?.focus();
          }}
        />
      )}
    </div>
  );
}
