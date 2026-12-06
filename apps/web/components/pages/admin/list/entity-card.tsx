import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export type CardStat = { label: string; value: ReactNode };

/**
 * One row of an admin list as a card: a banner with the status, an avatar, the name, up to three
 * labelled figures, a footer line and the action. Cards are the alternative to the table, so a
 * card carries the same facts as the row and nothing the table does not.
 */
export function EntityCard({
  avatar,
  title,
  subtitle,
  badge,
  stats,
  footer,
  action,
  muted = false,
}: {
  avatar: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  /** Sits in the banner's top right corner. */
  badge: ReactNode;
  stats: readonly CardStat[];
  footer?: ReactNode;
  action: ReactNode;
  /** A deactivated or revoked row reads quieter, as it does in the table. */
  muted?: boolean;
}) {
  return (
    <article
      className={cn(
        "glass-panel flex h-full flex-col overflow-hidden rounded-2xl text-ink",
        muted && "text-ink-muted",
      )}
    >
      <div className="relative h-16 bg-brand-soft">
        <div className="absolute top-3 right-3 flex flex-wrap justify-end gap-1">
          {badge}
        </div>
      </div>
      <div className="relative -mt-7 px-5">
        <div
          aria-hidden
          className="glass-raised grid size-14 place-items-center rounded-2xl text-lg font-semibold text-brand-ink"
        >
          {avatar}
        </div>
      </div>
      <div className="min-w-0 space-y-0.5 px-5 pt-3">
        <h3 className="text-base font-semibold [overflow-wrap:anywhere]">
          {title}
        </h3>
        {subtitle && (
          <p className="text-[13px] text-ink-muted [overflow-wrap:anywhere]">
            {subtitle}
          </p>
        )}
      </div>
      <dl
        className="glass-inset mx-5 mt-4 grid divide-x divide-line rounded-xl"
        style={{
          gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))`,
        }}
      >
        {stats.map((stat) => (
          <div key={stat.label} className="min-w-0 px-3 py-2.5">
            <dt className="text-xs text-ink-muted">{stat.label}</dt>
            <dd className="mt-0.5 text-sm font-semibold [overflow-wrap:anywhere]">
              {stat.value}
            </dd>
          </div>
        ))}
      </dl>
      {footer && (
        <p className="px-5 pt-3 text-[13px] text-ink-muted">{footer}</p>
      )}
      <div className="mt-auto px-5 pt-3 pb-5">{action}</div>
    </article>
  );
}

/** The grid the cards sit in. Each card is a list item so a screen reader counts them. */
export function CardGrid({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <ul
      aria-label={label}
      className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4"
    >
      {children}
    </ul>
  );
}
