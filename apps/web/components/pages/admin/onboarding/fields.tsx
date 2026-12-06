"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

// The inputs of the new-enterprise flow: a visible label tied to its control, a hint line, and
// the field's error announced and linked, in the same 44 px glass style as the sign-in fields.

export const CONTROL_CLASS =
  "h-11 w-full min-w-0 rounded-xl border border-line bg-glass-inset px-3.5 text-sm text-ink outline-none transition-shadow placeholder:text-ink-subtle focus-visible:border-brand focus-visible:ring-[3px] focus-visible:ring-brand/40 aria-invalid:border-danger-solid aria-invalid:ring-danger-solid/25";

type ControlProps = {
  id: string;
  "aria-invalid": true | undefined;
  "aria-describedby": string | undefined;
};

function Field({
  label,
  hint,
  error,
  optional = true,
  className,
  children,
}: {
  label: string;
  hint?: string;
  error?: string;
  /** Marks a field that may be left empty; the first chapter's name and slug are not. */
  optional?: boolean;
  className?: string;
  children: (props: ControlProps) => React.ReactNode;
}) {
  const id = React.useId();
  const describedBy =
    [hint ? `${id}-hint` : "", error ? `${id}-error` : ""]
      .filter(Boolean)
      .join(" ") || undefined;
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
        {optional && (
          <span className="ml-1.5 text-xs font-normal text-ink-subtle">
            optional
          </span>
        )}
      </label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": describedBy,
      })}
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-ink-muted">
          {hint}
        </p>
      )}
      {error && (
        <p
          id={`${id}-error`}
          role="alert"
          className="text-xs font-medium text-danger"
        >
          {error}
        </p>
      )}
    </div>
  );
}

export function TextField({
  label,
  value,
  onChange,
  error,
  hint,
  placeholder,
  optional,
  inputMode,
  type = "text",
  list,
  maxLength,
  className,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: string;
  placeholder?: string;
  optional?: boolean;
  inputMode?: "numeric" | "decimal" | "email" | "url" | "text";
  type?: "text" | "email" | "url" | "date";
  /** The id of a `<datalist>` of suggestions. */
  list?: string;
  maxLength?: number;
  className?: string;
}) {
  return (
    <Field
      label={label}
      hint={hint}
      error={error}
      optional={optional}
      className={className}
    >
      {(control) => (
        <input
          {...control}
          type={type}
          value={value}
          list={list}
          inputMode={inputMode}
          maxLength={maxLength}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
          className={CONTROL_CLASS}
        />
      )}
    </Field>
  );
}

export function NumberField(
  props: Omit<Parameters<typeof TextField>[0], "inputMode">,
) {
  return <TextField {...props} inputMode="decimal" />;
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  error,
  hint,
  optional,
  className,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: readonly (readonly [value: string, label: string])[];
  error?: string;
  hint?: string;
  optional?: boolean;
  className?: string;
}) {
  return (
    <Field
      label={label}
      hint={hint}
      error={error}
      optional={optional}
      className={className}
    >
      {(control) => (
        <select
          {...control}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className={cn(CONTROL_CLASS, "appearance-none pr-9")}
        >
          <option value="">Not provided</option>
          {options.map(([optionValue, optionLabel]) => (
            <option key={optionValue} value={optionValue}>
              {optionLabel}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export function TextAreaField({
  label,
  value,
  onChange,
  error,
  hint,
  placeholder,
  rows = 4,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: string;
  placeholder?: string;
  rows?: number;
}) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(control) => (
        <textarea
          {...control}
          value={value}
          rows={rows}
          placeholder={placeholder}
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
          className={cn(CONTROL_CLASS, "h-auto min-h-24 py-2.5")}
        />
      )}
    </Field>
  );
}

/** Pick any number of options, shown as pills that can be pressed on and off. */
export function ChoiceChips({
  label,
  options,
  selected,
  onChange,
  hint,
}: {
  label: string;
  options: readonly (readonly [value: string, label: string])[];
  selected: readonly string[];
  onChange: (selected: string[]) => void;
  hint?: string;
}) {
  const id = React.useId();
  return (
    <div role="group" aria-labelledby={id} className="space-y-1.5">
      <p id={id} className="text-sm font-medium text-ink">
        {label}
        <span className="ml-1.5 text-xs font-normal text-ink-subtle">
          optional
        </span>
      </p>
      <div className="flex flex-wrap gap-2">
        {options.map(([value, text]) => {
          const on = selected.includes(value);
          return (
            <button
              key={value}
              type="button"
              aria-pressed={on}
              onClick={() =>
                onChange(
                  on
                    ? selected.filter((item) => item !== value)
                    : [...selected, value],
                )
              }
              className={cn(
                "inline-flex h-11 items-center rounded-full border px-4 text-sm text-ink-muted transition-colors outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
                on
                  ? "border-success-line bg-brand-soft font-semibold text-ink"
                  : "border-line bg-glass",
              )}
            >
              {text}
            </button>
          );
        })}
      </div>
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
    </div>
  );
}
