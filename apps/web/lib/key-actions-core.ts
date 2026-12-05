import { characterCount } from "./character-count";
import type { IdentityApi, IdentityFailure } from "./identity-api";
import { WorkerUnavailableError, type Session } from "./session-core";

// The logic behind the SDK key Server Actions. The identity API, the session check and the
// page refresh are passed in so tests can drive them; `key-actions.ts` binds the real ones.
// A new key's token is returned to the caller once and is never logged, stored or put in a
// message; later loads of the key list carry the visible prefix only.

/**
 * The key name length the worker enforces (api/openapi/identity.json, KeyCreate), in code points
 * as the worker counts them (`characterCount`).
 */
export const KEY_NAME_MAX_LENGTH = 80;

/** The shape `useActionState` carries between submissions of the create form. */
export type CreateKeyState =
  | { status: "idle" }
  | { status: "created"; name: string; visiblePrefix: string; token: string }
  | {
      status: "error";
      message: string;
      /** The field the message is about, so the form can mark it invalid. */
      field?: "name";
      /** The submitted name, so the form can refill it. */
      name?: string;
    };

export type RevokeKeyResult =
  | { status: "revoked" }
  | {
      status: "error";
      /** `not_found` is a key the worker does not show this enterprise. */
      reason: "not_found" | "failed";
      message: string;
    };

type Identity = Pick<IdentityApi, "createOwnKey" | "revokeOwnKey">;

type Deps = {
  identity: Identity;
  /**
   * The shared session guard. It redirects or throws when nobody is signed in, which stops
   * the action; a worker outage is caught here and reported.
   */
  requireSession: () => Promise<Pick<Session, "user">>;
  /** Re-renders the page's server data so the key list reflects the change. */
  refresh: () => void;
};

const ADMIN_REFUSAL =
  "Platform admins manage SDK keys from the admin dashboard, not from Settings.";
const UNAVAILABLE =
  "SDK keys are unavailable right now. Try again in a moment.";
const KEY_NOT_FOUND = "Key not found.";
const KEY_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Wording for failures that mean the same thing for create and revoke. */
function commonFailureText(failure: IdentityFailure): string {
  switch (failure.kind) {
    case "unauthenticated":
      return "Your session has expired. Sign in again.";
    case "forbidden":
      return "This account cannot manage SDK keys.";
    case "rate_limited":
      return "Too many requests. Try again shortly.";
    default:
      return UNAVAILABLE;
  }
}

/**
 * The worker's `409` details for key creation (identity_store.create_key). Key names need not be
 * unique, so a conflict is always the account's state, never the name.
 */
export const KEY_REFUSAL_DETAILS = {
  userDeactivated: "User is deactivated",
  enterpriseSuspended: "Enterprise is suspended",
} as const;

function keyRefusalText(detail: string): string {
  switch (detail) {
    case KEY_REFUSAL_DETAILS.userDeactivated:
      return "Your account has been deactivated, so it cannot create SDK keys. Contact your administrator.";
    case KEY_REFUSAL_DETAILS.enterpriseSuspended:
      return "Your enterprise is suspended, so no SDK keys can be created. Contact your administrator.";
    default:
      return "Your account cannot create SDK keys right now. Contact your administrator.";
  }
}

export function createKeyActions({ identity, requireSession, refresh }: Deps) {
  /** The member session, or the error text for why this call cannot go ahead. */
  async function memberOrRefusal(): Promise<{ refusal: string | null }> {
    let session: Pick<Session, "user">;
    try {
      session = await requireSession();
    } catch (error) {
      if (error instanceof WorkerUnavailableError)
        return { refusal: UNAVAILABLE };
      throw error;
    }
    return {
      refusal: session.user.role === "platform_admin" ? ADMIN_REFUSAL : null,
    };
  }

  async function create(
    _previous: CreateKeyState,
    form: FormData,
  ): Promise<CreateKeyState> {
    const { refusal } = await memberOrRefusal();
    if (refusal) return { status: "error", message: refusal };

    const raw = form.get("name");
    const name = typeof raw === "string" ? raw.trim() : "";
    if (!name)
      return {
        status: "error",
        field: "name",
        message:
          "Enter a name for the key, such as the service that will use it.",
      };
    if (characterCount(name) > KEY_NAME_MAX_LENGTH)
      return {
        status: "error",
        field: "name",
        name,
        message: `Use at most ${KEY_NAME_MAX_LENGTH} characters for the name.`,
      };

    const result = await identity.createOwnKey(name);
    if (result.ok) {
      refresh();
      return {
        status: "created",
        name: result.data.name,
        visiblePrefix: result.data.visible_prefix,
        token: result.data.token,
      };
    }
    if (result.kind === "conflict")
      return { status: "error", name, message: keyRefusalText(result.message) };
    if (result.kind === "invalid_request")
      return {
        status: "error",
        field: "name",
        name,
        message: result.message || "The key name was rejected.",
      };
    return { status: "error", name, message: commonFailureText(result) };
  }

  async function revoke(keyId: string): Promise<RevokeKeyResult> {
    const { refusal } = await memberOrRefusal();
    if (refusal) return { status: "error", reason: "failed", message: refusal };
    if (!KEY_ID_PATTERN.test(keyId))
      return { status: "error", reason: "not_found", message: KEY_NOT_FOUND };

    const result = await identity.revokeOwnKey(keyId);
    if (result.ok) {
      refresh();
      return { status: "revoked" };
    }
    if (result.kind === "not_found") {
      // The key may have been removed elsewhere, so the list on screen is out of date.
      refresh();
      return { status: "error", reason: "not_found", message: KEY_NOT_FOUND };
    }
    return {
      status: "error",
      reason: "failed",
      message: commonFailureText(result),
    };
  }

  return { create, revoke };
}
