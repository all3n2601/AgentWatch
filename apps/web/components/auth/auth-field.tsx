import * as React from "react";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

/** Input styling shared by every sign-in field: a 44 px touch target on the glass card. */
export const AUTH_INPUT_CLASS =
  "h-11 rounded-xl border-line bg-glass-inset px-3.5 text-base text-ink shadow-none placeholder:text-ink-subtle focus-visible:border-brand focus-visible:ring-brand/40 aria-invalid:border-danger-solid aria-invalid:ring-danger-solid/25";

/** A labelled field; the label stays visible and is tied to the input by `htmlFor`. */
export function AuthField({
  id,
  label,
  hint,
  hintId,
  className,
  ...inputProps
}: Omit<React.ComponentProps<typeof Input>, "id"> & {
  id: string;
  label: string;
  hint?: string;
  hintId?: string;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <Input
        id={id}
        className={cn(AUTH_INPUT_CLASS, className)}
        {...inputProps}
      />
      {hint && (
        <p id={hintId} className="text-xs text-ink-muted">
          {hint}
        </p>
      )}
    </div>
  );
}
