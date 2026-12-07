// Bulk actions on the enterprise page: the existing one-record actions run one after another over
// the selected rows. They run in turn (each one refreshes the page's data and the worker applies
// them in order), a failure never stops the rest, and the summary says exactly what was and was
// not done, so a half-finished batch is never reported as done.

export type BulkOutcome =
  { status: "ok"; message: string } | { status: "error"; message: string };
export type BulkFailure = { label: string; message: string };
export type BulkResult = {
  total: number;
  succeeded: number;
  failures: BulkFailure[];
};

const MAX_LISTED_FAILURES = 3;

export async function runBulk<T>(
  items: readonly T[],
  act: (item: T) => Promise<BulkOutcome>,
  labelOf: (item: T) => string,
): Promise<BulkResult> {
  const failures: BulkFailure[] = [];
  let succeeded = 0;
  for (const item of items) {
    try {
      const outcome = await act(item);
      if (outcome.status === "ok") succeeded += 1;
      else failures.push({ label: labelOf(item), message: outcome.message });
    } catch {
      failures.push({
        label: labelOf(item),
        message: "The request did not complete.",
      });
    }
  }
  return { total: items.length, succeeded, failures };
}

/** "3 users deactivated.", or what was done, then what was not and why. */
export function bulkSummary(
  done: string,
  noun: { one: string; many: string },
  result: BulkResult,
): string {
  const word = (count: number) => (count === 1 ? noun.one : noun.many);
  if (result.failures.length === 0)
    return `${result.succeeded} ${word(result.succeeded)} ${done}.`;
  const listed = result.failures
    .slice(0, MAX_LISTED_FAILURES)
    .map(
      (failure) => `${failure.label} (${failure.message.replace(/\.$/, "")})`,
    )
    .join("; ");
  const more = result.failures.length - MAX_LISTED_FAILURES;
  const lead =
    result.succeeded === 0
      ? `None of the ${result.total} ${noun.many} were ${done}.`
      : `${result.succeeded} of ${result.total} ${noun.many} ${done}.`;
  return `${lead} Not done: ${listed}${more > 0 ? `; and ${more} more` : ""}.`;
}

/** The result as a confirm sheet's outcome: an error only when nothing was done. */
export function bulkOutcome(
  done: string,
  noun: { one: string; many: string },
  result: BulkResult,
): BulkOutcome {
  const message = bulkSummary(done, noun, result);
  return result.succeeded > 0
    ? { status: "ok", message }
    : { status: "error", message };
}
