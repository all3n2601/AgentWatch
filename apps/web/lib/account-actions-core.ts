import { MIN_NEW_PASSWORD_LENGTH } from "./auth-actions-core";
import { characterCount } from "./character-count";
import type { IdentityApi } from "./identity-api";
import { WorkerUnavailableError, type Session } from "./session-core";

// The logic behind the signed-in user's own account Server Actions (Settings > Account). The
// identity API and the session check are passed in so tests can drive them; `account-actions.ts`
// binds the real ones. Passwords are only passed to the worker: never logged, returned, kept in
// state or put into a message.

/**
 * The longest password the worker accepts (api/openapi/identity.json, ChangePasswordRequest), in
 * code points as Python `len()` counts them (`characterCount`).
 */
export const MAX_NEW_PASSWORD_LENGTH = 256;
/**
 * The worker's `400` detail for a wrong current password (identity.json, change-password). A
 * `422` for a body the worker rejects carries its own validation text instead.
 */
export const CURRENT_PASSWORD_INCORRECT = "Current password is incorrect";
/**
 * The worker's `422` detail for a new password equal to the current one. The form refuses that
 * before calling the worker; the worker refuses it too, for any other client.
 */
export const NEW_PASSWORD_UNCHANGED =
  "new password must differ from the current password";
const NEW_PASSWORD_UNCHANGED_TEXT =
  "Choose a new password that differs from your current one.";

export type ChangePasswordField =
  "currentPassword" | "newPassword" | "confirmPassword";

/** The shape `useActionState` carries between submissions of the change-password form. */
export type ChangePasswordState =
  | { status: "idle" }
  | { status: "changed"; message: string }
  | {
      status: "error";
      message: string;
      /** The field the message is about, so the form can mark it invalid. */
      field?: ChangePasswordField;
    };

type Identity = Pick<IdentityApi, "changePassword">;

type Deps = {
  identity: Identity;
  /**
   * The shared session guard. It redirects or throws when nobody is signed in, which stops
   * the action; a worker outage is caught here and reported.
   */
  requireSession: () => Promise<Pick<Session, "user">>;
};

const UNAVAILABLE =
  "Changing your password is unavailable right now. Try again in a moment.";

function fieldText(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function error(
  message: string,
  field?: ChangePasswordField,
): ChangePasswordState {
  return field
    ? { status: "error", message, field }
    : { status: "error", message };
}

const SECONDS_PER_MINUTE = 60;

function waitText(seconds: number | null) {
  if (seconds === null) return "Try again later.";
  if (seconds < SECONDS_PER_MINUTE)
    return `Try again in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`;
  const minutes = Math.ceil(seconds / SECONDS_PER_MINUTE);
  return `Try again in ${minutes} ${minutes === 1 ? "minute" : "minutes"}.`;
}

/** Wrong current passwords share the sign-in lockout, so say so rather than only "wait". */
function retryText(seconds: number | null) {
  return `Too many attempts. ${waitText(seconds)} Wrong current passwords count toward the same limit as failed sign-ins.`;
}

export function createAccountActions({ identity, requireSession }: Deps) {
  async function changePassword(
    _previous: ChangePasswordState,
    form: FormData,
  ): Promise<ChangePasswordState> {
    try {
      await requireSession();
    } catch (caught) {
      if (caught instanceof WorkerUnavailableError) return error(UNAVAILABLE);
      throw caught;
    }

    const current = fieldText(form, "currentPassword");
    const next = fieldText(form, "newPassword");
    if (!current)
      return error("Enter your current password.", "currentPassword");
    const nextCharacters = characterCount(next);
    if (nextCharacters < MIN_NEW_PASSWORD_LENGTH)
      return error(
        `Use at least ${MIN_NEW_PASSWORD_LENGTH} characters for your new password.`,
        "newPassword",
      );
    if (nextCharacters > MAX_NEW_PASSWORD_LENGTH)
      return error(
        `Use at most ${MAX_NEW_PASSWORD_LENGTH} characters for your new password.`,
        "newPassword",
      );
    if (next !== fieldText(form, "confirmPassword"))
      return error("The two new passwords do not match.", "confirmPassword");
    if (next === current)
      return error(NEW_PASSWORD_UNCHANGED_TEXT, "newPassword");

    const result = await identity.changePassword(current, next);
    if (result.ok) {
      const others = result.data.other_sessions_revoked;
      return {
        status: "changed",
        message:
          others === 0
            ? "Your password was changed. You stay signed in here; you had no other sessions."
            : `Your password was changed. ${others} other ${others === 1 ? "session was" : "sessions were"} signed out; you stay signed in here.`,
      };
    }
    switch (result.kind) {
      case "invalid_request":
        // The worker's text names the rule (length, characters), never the password.
        if (result.message === CURRENT_PASSWORD_INCORRECT)
          return error(
            "Your current password is incorrect. Check it and try again, or ask your administrator for a reset link if you have forgotten it.",
            "currentPassword",
          );
        if (result.message === NEW_PASSWORD_UNCHANGED)
          return error(NEW_PASSWORD_UNCHANGED_TEXT, "newPassword");
        return error(result.message, "newPassword");
      case "rate_limited":
        return error(retryText(result.retryAfterSeconds));
      case "unauthenticated":
        return error(
          "Your session has ended. Sign in again to change your password.",
        );
      case "forbidden":
        return error(
          "This account cannot change its password. Contact your administrator.",
        );
      default:
        return error(UNAVAILABLE);
    }
  }

  return { changePassword };
}
