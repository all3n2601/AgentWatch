import type { AuditRow } from "./admin-data";
import { durationWords } from "./analysis-format";

// The overview's "Recent admin activity" feed: each audit event as one sentence, who did it and
// how long ago. The Audit log keeps the raw codes, ids and times; this is the readable summary.

/** One sentence per audit action the worker records; an unknown action keeps its raw code. */
const ACTION_SENTENCES: Record<string, string> = {
  "enterprise.created": "Created an enterprise",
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
      detail: event.detail,
    };
  });
}
