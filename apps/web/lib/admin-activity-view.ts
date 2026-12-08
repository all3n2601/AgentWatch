import type { AuditRow } from "./admin-data";
import { durationWords } from "./analysis-format";

// The overview's "Recent admin activity" feed: each audit event as one sentence, who did it and
// how long ago. The Audit log keeps the raw codes, ids and times; this is the readable summary.

/** One sentence per audit action the worker records; an unknown action keeps its raw code. */
const ACTION_SENTENCES: Record<string, string> = {
  "enterprise.created": "Created an enterprise",
  "enterprise.profile_created": "Created an enterprise profile",
  "enterprise.profile_updated": "Updated an enterprise profile",
  "enterprise.status_changed": "Changed an enterprise's status",
  "invite.accepted": "Accepted an invite",
  "invite.created": "Created an invite",
  "key.created": "Created an SDK key",
  "key.revoked": "Revoked an SDK key",
  "login.failed": "Sign-in failed",
  "login.succeeded": "Signed in",
  "password.changed": "Changed a password",
  "password.reset": "Reset a password",
  "password.reset_requested": "Asked for a password reset",
  "user.created": "Created a user",
  "user.sessions_revoked": "Signed a user out everywhere",
  "user.status_changed": "Changed a user's status",
};

/** The actions whose detail is the profile sections that were written (`sections: ["company"]`). */
const PROFILE_ACTIONS = new Set([
  "enterprise.profile_created",
  "enterprise.profile_updated",
]);

/**
 * The detail as the feed shows it. A profile write carries its section names as a JSON list;
 * those read as words. Any other detail, and a profile detail in an unexpected shape, is kept as
 * the worker wrote it, so nothing is dropped or guessed.
 */
function readableDetail(action: string, detail: string): string {
  if (!PROFILE_ACTIONS.has(action)) return detail;
  const listed = /^sections: (\[.*\])$/.exec(detail)?.[1];
  if (!listed) return detail;
  try {
    const names: unknown = JSON.parse(listed);
    if (
      Array.isArray(names) &&
      names.length > 0 &&
      names.every((name) => typeof name === "string")
    )
      return `Sections: ${names.join(", ")}`;
  } catch {
    // Not a JSON list after all: fall through and keep the raw detail.
  }
  return detail;
}

export type ActivityItem = {
  id: number;
  /** Two letters of the actor's email, or "–" when no signed-in user caused the event. */
  initials: string;
  sentence: string;
  /** The actor's email or id; "No signed-in user" when there is none. */
  actor: string;
  /** "35 minutes ago"; the event's own time is the `at` attribute of the rendered element. */
  ago: string;
  at: string;
  detail: string;
};

export function activityView(
  events: readonly AuditRow[],
  now: Date,
): ActivityItem[] {
  return events.map((event) => {
    const actor = event.actor?.email ?? event.actor?.userId ?? null;
    return {
      id: event.eventId,
      initials: actor ? actor.slice(0, 2).toUpperCase() : "–",
      sentence: ACTION_SENTENCES[event.action] ?? event.action,
      actor: actor ?? "No signed-in user",
      ago: `${durationWords(now.getTime() - Date.parse(event.at))} ago`,
      at: event.at,
      detail: readableDetail(event.action, event.detail),
    };
  });
}
