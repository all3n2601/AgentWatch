import * as React from "react";

/** A titled region of an admin page; the heading names it for assistive technology. */
export function AdminSection({
  id,
  title,
  description,
  children,
}: {
  id: string;
  title: string;
  description?: React.ReactNode;
  children: React.ReactNode;
}) {
  const headingId = `${id}-heading`;
  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <div>
        <h2 id={headingId} className="text-base font-semibold text-ink">
          {title}
        </h2>
        {description && (
          <p className="mt-0.5 text-sm text-ink-muted">{description}</p>
        )}
      </div>
      {children}
    </section>
  );
}

/** Shown in place of a section's content while the server loads it. */
export function SectionLoading({ label }: { label: string }) {
  return (
    <p
      role="status"
      className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted"
    >
      {label}
    </p>
  );
}
