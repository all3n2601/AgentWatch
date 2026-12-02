"use client";

import * as React from "react";
import { Plus, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { createKeyAction } from "@/lib/key-actions";
import {
  KEY_NAME_MAX_LENGTH,
  type CreateKeyState,
} from "@/lib/key-actions-core";
import type { OwnKeysResult } from "@/lib/own-keys";
import { cn } from "@/lib/utils";
import { KeyList } from "./key-list";
import { NewKeyNotice, type RevealedKey } from "./new-key-notice";

/** The form state without a token: the token is held separately so it can be dismissed. */
type FormState = Exclude<CreateKeyState, { status: "created" }>;
const IDLE: FormState = { status: "idle" };

function Alert({ children, id }: { children: React.ReactNode; id?: string }) {
  return (
    <p
      id={id}
      className={cn(
        "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
        TONE_SURFACE.danger,
      )}
    >
      <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </p>
  );
}

function CreateKeyForm({
  onCreated,
}: {
  onCreated: (key: RevealedKey) => void;
}) {
  const [state, formAction, pending] = React.useActionState<
    FormState,
    FormData
  >(async (previous, form): Promise<FormState> => {
    const result = await createKeyAction(previous, form);
    if (result.status === "created") {
      const { name, visiblePrefix, token } = result;
      onCreated({ name, visiblePrefix, token });
      // The token is handed to the caller and not kept in this form's state.
      return IDLE;
    }
    return result;
  }, IDLE);
  const messageId = React.useId();
  const nameInvalid = state.status === "error" && state.field === "name";
  return (
    <form action={formAction} className="space-y-3">
      <div className="space-y-1.5">
        <label
          htmlFor="key-name"
          className="block text-sm font-medium text-ink"
        >
          Key name
        </label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            id="key-name"
            name="name"
            required
            maxLength={KEY_NAME_MAX_LENGTH}
            autoComplete="off"
            spellCheck={false}
            placeholder="For example, ci-pipeline"
            defaultValue={state.status === "error" ? (state.name ?? "") : ""}
            aria-invalid={nameInvalid || undefined}
            aria-describedby={`key-name-hint${state.status === "error" ? ` ${messageId}` : ""}`}
            className="h-11 min-w-0 flex-1 rounded-xl border-line bg-glass-inset px-3.5 text-base text-ink shadow-none placeholder:text-ink-subtle focus-visible:border-brand focus-visible:ring-brand/40 aria-invalid:border-danger-solid aria-invalid:ring-danger-solid/25"
          />
          <Button
            type="submit"
            variant="brand"
            size="pill"
            disabled={pending}
            aria-busy={pending}
            className="shrink-0"
          >
            <Plus aria-hidden />
            {pending ? "Creating" : "Create key"}
          </Button>
        </div>
        <p id="key-name-hint" className="text-xs text-ink-muted">
          Name the service that will use the key, up to {KEY_NAME_MAX_LENGTH}{" "}
          characters. Names must be unique in your enterprise.
        </p>
      </div>
      <div aria-live="polite" aria-atomic="true">
        {state.status === "error" && (
          <Alert id={messageId}>{state.message}</Alert>
        )}
      </div>
    </form>
  );
}

/**
 * The enterprise's SDK keys: create one, see its token once, list the keys and revoke them.
 * `keys` is read on the server; this component only holds the one-time token and dialogs.
 */
export function KeyManager({ keys }: { keys: OwnKeysResult }) {
  const [revealed, setRevealed] = React.useState<RevealedKey | null>(null);
  return (
    <div className="space-y-5">
      <div className="space-y-3">
        <h3 className="text-base font-semibold text-ink">Create a key</h3>
        <CreateKeyForm onCreated={setRevealed} />
        {revealed && (
          <NewKeyNotice
            revealed={revealed}
            onDismiss={() => setRevealed(null)}
          />
        )}
      </div>
      <div className="space-y-3">
        <h3 className="text-base font-semibold text-ink">Your keys</h3>
        {keys.status === "ok" ? (
          <KeyList keys={keys.keys} />
        ) : (
          <p
            role="alert"
            className={cn(
              "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
              TONE_SURFACE.warning,
            )}
          >
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>
              The key list is unavailable, which is not the same as having no
              keys. {keys.message}
            </span>
          </p>
        )}
      </div>
    </div>
  );
}

/** Shown while the key list loads on the server. */
export function KeyManagerSkeleton() {
  return (
    <p
      role="status"
      aria-live="polite"
      className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted"
    >
      Loading SDK keys
    </p>
  );
}
