// Paging shared by the platform-admin list pages (Enterprises, Users, SDK keys). The rows come
// from the server in full; the browser derives the page, so a changed filter or page size can
// never leave the page past the end.

export const PAGE_SIZES = [10, 25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;

export type ListPage<T> = {
  rows: T[];
  /** The zero-based page shown, clamped into range. */
  page: number;
  pageCount: number;
  /** One-based position of the first and last row shown; both 0 when there are none. */
  first: number;
  last: number;
  total: number;
};

export function paginate<T>(
  rows: readonly T[],
  requestedPage: number,
  pageSize: number = DEFAULT_PAGE_SIZE,
): ListPage<T> {
  const size = Math.max(1, Math.trunc(pageSize));
  const pageCount = Math.max(1, Math.ceil(rows.length / size));
  const page = Math.min(Math.max(0, Math.trunc(requestedPage)), pageCount - 1);
  const start = page * size;
  const shown = rows.slice(start, start + size);
  return {
    rows: shown,
    page,
    pageCount,
    first: shown.length === 0 ? 0 : start + 1,
    last: start + shown.length,
    total: rows.length,
  };
}

export type PageSlot = number | "gap";

/**
 * The page buttons to show: the first, the last and `around` pages either side of the current
 * one, with a "gap" where pages are left out. Zero-based page numbers.
 */
export function pageSlots(
  page: number,
  pageCount: number,
  around = 1,
): PageSlot[] {
  const wanted = new Set<number>([0, pageCount - 1]);
  for (let offset = -around; offset <= around; offset += 1)
    wanted.add(page + offset);
  const pages = [...wanted]
    .filter((candidate) => candidate >= 0 && candidate < pageCount)
    .sort((a, b) => a - b);
  const slots: PageSlot[] = [];
  pages.forEach((candidate, index) => {
    const previous = pages[index - 1];
    if (previous !== undefined && candidate - previous > 1) slots.push("gap");
    slots.push(candidate);
  });
  return slots;
}
