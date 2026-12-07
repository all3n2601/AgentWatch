import { AdminAlert } from "../admin-alert";

/**
 * Stands in for one overview section the worker could not answer. It says so and never
 * renders an empty list or a zero, which would read as "nothing happened".
 */
export function SectionUnavailable({
  what,
  message,
}: {
  /** What could not be read, for example "The weekly run counts". */
  what: string;
  message: string;
}) {
  return (
    <AdminAlert tone="warning" role="status">
      {what} could not be read. {message} This is not the same as having none.
    </AdminAlert>
  );
}
