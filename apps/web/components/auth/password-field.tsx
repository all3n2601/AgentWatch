"use client";

import { Eye, EyeOff } from "lucide-react";
import * as React from "react";
import { AUTH_INPUT_CLASS } from "@/components/auth/auth-field";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

/**
 * A password input with a show/hide toggle. `autoComplete` is required so password managers
 * fill (`current-password`) or suggest (`new-password`) correctly. The value is never kept in
 * React state; it stays in the DOM input.
 */
export function PasswordField({
  id,
  name,
  label,
  autoComplete,
  hint,
  invalid,
  describedBy,
}: {
  id: string;
  name: string;
  label: string;
  autoComplete: "current-password" | "new-password";
  hint?: string;
  invalid?: boolean;
  /** The id of the message that describes this field's error, when it has one. */
  describedBy?: string;
}) {
  const [visible, setVisible] = React.useState(false);
  const hintId = `${id}-hint`;
  const describedByIds =
    [hint ? hintId : null, invalid ? describedBy : null]
      .filter(Boolean)
      .join(" ") || undefined;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <div className="relative">
        <Input
          id={id}
          name={name}
          type={visible ? "text" : "password"}
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          required
          aria-invalid={invalid || undefined}
          aria-describedby={describedByIds}
          className={cn(AUTH_INPUT_CLASS, "pr-12")}
        />
        <button
          type="button"
          onClick={() => setVisible((shown) => !shown)}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-xl text-ink-muted outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40"
        >
          {visible ? (
            <EyeOff className="size-5" aria-hidden />
          ) : (
            <Eye className="size-5" aria-hidden />
          )}
        </button>
      </div>
      {hint && (
        <p id={hintId} className="text-xs text-ink-muted">
          {hint}
        </p>
      )}
    </div>
  );
}
