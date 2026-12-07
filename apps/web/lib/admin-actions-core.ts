import { inviteUrl, resetUrl, type LinkOrigin } from "./admin-links";
import { characterCount } from "./character-count";
import {
  ENTERPRISE_NAME_MAX_LENGTH,
  ENTERPRISE_SLUG_HINT,
  ENTERPRISE_SLUG_PATTERN,
  MAX_INVITEES,
  enterpriseProfileSchema,
} from "./enterprise-profile";
import type { IdentityApi, IdentityFailure } from "./identity-api";
import { WorkerUnavailableError, type Session } from "./session-core";

// The logic behind the platform admin Server Actions. The identity API, the session check, the
// link origin and the page refresh are passed in so tests can drive them; `admin-actions.ts`
// binds the real ones. Every action starts with the admin check and returns before any worker
// call when the session is not a platform admin. An invite or reset token is returned to the
// caller once, inside a link, and is never logged, stored or put in a message.

/**
 * Limits from api/openapi/identity.json (EnterpriseCreate, InviteCreate), in code points as the
 * worker counts them (`characterCount`).
 */
export {
  ENTERPRISE_NAME_MAX_LENGTH,
  ENTERPRISE_SLUG_HINT,
  ENTERPRISE_SLUG_PATTERN,
} from "./enterprise-profile";
export const INVITE_EMAIL_MIN_LENGTH = 3;
export const INVITE_EMAIL_MAX_LENGTH = 254;

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+$/;

export type EnterpriseStatus = "active" | "suspended";
export type UserStatus = "active" | "deactivated";

/** The result of a confirmed or one-click change. `message` is what the page announces. */
export type AdminResult =
  { status: "ok"; message: string } | { status: "error"; message: string };

/** A one-time link for an invite or a password reset. */
export type LinkResult =
  | {
      status: "ok";
      /** The full link, with its token. Held in component state only; never stored. */
      link: string;
      /** ISO time from the worker after which the link no longer works. */
      expiresAt: string;
      email: string;
      message?: string;
    }
  | { status: "error"; message: string };

/** What happened to one invitee after the enterprise was created. A link is shown once. */
export type InviteOutcome =
  | { status: "ok"; email: string; link: string; expiresAt: string }
  | { status: "error"; email: string; message: string };

/** The result of creating an enterprise with its declared profile and first invitations. */
export type NewEnterpriseResult =
  | {
      status: "ok";
      enterpriseId: string;
      name: string;
      message: string;
      invites: InviteOutcome[];
    }
  | {
      status: "error";
      message: string;
      /** The part of the flow the problem belongs to, so the page can open it. */
      field?: "name" | "slug" | "profile" | "invitees";
    };

export type InviteState =
  | { status: "idle" }
  | Extract<LinkResult, { status: "ok" }>
  | {
      status: "error";
      message: string;
      field?: "email";
      email?: string;
    };

type Identity = Pick<
  IdentityApi,
  | "createEnterprise"
  | "putEnterpriseProfile"
  | "setEnterpriseStatus"
  | "setUserStatus"
  | "revokeUserSessions"
  | "createPasswordReset"
  | "createInvite"
  | "revokeAnyKey"
>;

type Deps = {
  identity: Identity;
  /**
   * The shared session guard. It redirects or throws when nobody is signed in, which stops
   * the action; a worker outage is caught here and reported.
   */
  requireSession: () => Promise<Pick<Session, "user">>;
  /** Re-renders the page's server data so the lists reflect the change. */
  refresh: () => void;
  /** The trusted origin for invite and reset links (lib/admin-links.ts `resolveLinkOrigin`). */
  linkOrigin: () => Promise<LinkOrigin>;
};

const NOT_ADMIN = "Only platform admins can do that.";
const UNAVAILABLE =
  "The account service is unavailable right now. Try again in a moment.";
const NOT_FOUND =
  "That record no longer exists. Refresh the page to see the current list.";

/**
 * Wording for a worker failure. A conflict or a rejected request carries the worker's own
 * text (it never echoes request values), such as the refusal to deactivate yourself; the
 * rest are fixed so a transport detail never reaches the page.
 */
function failureText(failure: IdentityFailure): string {
  switch (failure.kind) {
    case "unauthenticated":
      return "Your session has expired. Sign in again.";
    case "forbidden":
      return "This account cannot do that.";
    case "not_found":
      return NOT_FOUND;
    case "rate_limited":
      return "Too many requests. Try again shortly.";
    case "conflict":
    case "invalid_request":
      return failure.message;
    default:
      return UNAVAILABLE;
  }
}

const isUuid = (value: string) => UUID_PATTERN.test(value);
const plural = (count: number, one: string, many: string) =>
  `${count} ${count === 1 ? one : many}`;
const text = (form: FormData, name: string) => {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
};

export function createAdminActions({
  identity,
  requireSession,
  refresh,
  linkOrigin,
}: Deps) {
  /** The reason this call cannot go ahead, or null for a platform admin. */
  async function refusal(): Promise<string | null> {
    let session: Pick<Session, "user">;
    try {
      session = await requireSession();
    } catch (error) {
      if (error instanceof WorkerUnavailableError) return UNAVAILABLE;
      throw error;
    }
    return session.user.role === "platform_admin" ? null : NOT_ADMIN;
  }

  /**
   * Creates the enterprise with its declared profile in one worker call (so a profile that
   * cannot be stored creates nothing), then invites each person one by one. A failed invitation
   * is reported beside the others and never undoes the enterprise.
   */
  async function createEnterpriseWithProfile(input: {
    name: string;
    slug: string;
    profile: unknown;
    invitees: readonly string[];
  }): Promise<NewEnterpriseResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };

    const name = input.name.trim();
    const slug = input.slug.trim().toLowerCase();
    if (!name || characterCount(name) > ENTERPRISE_NAME_MAX_LENGTH)
      return {
        status: "error",
        field: "name",
        message: name
          ? `Use at most ${ENTERPRISE_NAME_MAX_LENGTH} characters for the name.`
          : "Enter the enterprise's name.",
      };
    if (!ENTERPRISE_SLUG_PATTERN.test(slug))
      return {
        status: "error",
        field: "slug",
        message: `The slug must be ${ENTERPRISE_SLUG_HINT}`,
      };
    const profile = enterpriseProfileSchema.safeParse(input.profile);
    if (!profile.success)
      return {
        status: "error",
        field: "profile",
        message:
          "Some details are not valid. Go back to the chapter that is marked and fix it.",
      };
    const invitees = [...new Set(input.invitees.map((email) => email.trim()))];
    if (
      invitees.length > MAX_INVITEES ||
      invitees.some(
        (email) =>
          characterCount(email) < INVITE_EMAIL_MIN_LENGTH ||
          characterCount(email) > INVITE_EMAIL_MAX_LENGTH ||
          !EMAIL_SHAPE.test(email),
      )
    )
      return {
        status: "error",
        field: "invitees",
        message: `Invite at most ${MAX_INVITEES} people, each by a valid email address.`,
      };
    // Links need the page's trusted origin; learn it before anything is created.
    let linkBase = "";
    if (invitees.length > 0) {
      const origin = await linkOrigin();
      if (!origin.ok) return { status: "error", message: origin.message };
      linkBase = origin.origin;
    }

    const created = await identity.createEnterprise({
      name,
      slug,
      profile: profile.data,
    });
    if (!created.ok)
      return {
        status: "error",
        field: created.kind === "conflict" ? "slug" : undefined,
        message: failureText(created),
      };

    const invites: InviteOutcome[] = [];
    for (const email of invitees) {
      const invite = await identity.createInvite({
        email,
        role: "enterprise_member",
        enterprise_id: created.data.enterprise_id,
      });
      invites.push(
        invite.ok
          ? {
              status: "ok",
              email: invite.data.email,
              link: inviteUrl(linkBase, invite.data.token),
              expiresAt: invite.data.expires_at,
            }
          : { status: "error", email, message: failureText(invite) },
      );
    }
    refresh();
    return {
      status: "ok",
      enterpriseId: created.data.enterprise_id,
      name: created.data.name,
      message: `Enterprise “${created.data.name}” was created.`,
      invites,
    };
  }

  /**
   * Saves an edited declared profile. `expectedUpdatedAt` is the time the editor read the profile
   * (null when there was none); the worker refuses the save when someone saved a newer one in
   * between, so an edit never silently overwrites another admin's.
   */
  async function saveEnterpriseProfile(
    enterpriseId: string,
    profileInput: unknown,
    expectedUpdatedAt: string | null,
  ): Promise<AdminResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(enterpriseId)) return { status: "error", message: NOT_FOUND };
    if (
      expectedUpdatedAt !== null &&
      (typeof expectedUpdatedAt !== "string" ||
        Number.isNaN(Date.parse(expectedUpdatedAt)))
    )
      return {
        status: "error",
        message: "The editor lost track of the saved profile. Reopen it.",
      };
    const profile = enterpriseProfileSchema.safeParse(profileInput);
    if (!profile.success)
      return {
        status: "error",
        message:
          "The profile has a value that cannot be saved. Check the fields.",
      };
    const result = await identity.putEnterpriseProfile(
      enterpriseId,
      profile.data,
      expectedUpdatedAt,
    );
    if (!result.ok)
      return {
        status: "error",
        message:
          result.kind === "conflict"
            ? "Someone saved this profile after you opened it. Close the editor and open it again to see their version."
            : failureText(result),
      };
    refresh();
    return { status: "ok", message: "The declared profile was saved." };
  }

  async function setEnterpriseStatus(
    enterpriseId: string,
    status: EnterpriseStatus,
  ): Promise<AdminResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(enterpriseId)) return { status: "error", message: NOT_FOUND };
    if (status !== "active" && status !== "suspended")
      return { status: "error", message: "Unknown enterprise status." };

    const result = await identity.setEnterpriseStatus(enterpriseId, status);
    if (!result.ok) return { status: "error", message: failureText(result) };
    refresh();
    return {
      status: "ok",
      message:
        status === "suspended"
          ? `Enterprise “${result.data.name}” is suspended. Its users and keys are refused until it is reactivated.`
          : `Enterprise “${result.data.name}” is active again.`,
    };
  }

  /**
   * `revokeKeys` applies to deactivation only: the worker then also revokes every active SDK
   * key whose creator is this user. Keys belong to the enterprise, so keys other members
   * created keep working.
   */
  async function setUserStatus(
    userId: string,
    status: UserStatus,
    revokeKeys = false,
  ): Promise<AdminResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(userId)) return { status: "error", message: NOT_FOUND };
    if (status !== "active" && status !== "deactivated")
      return { status: "error", message: "Unknown user status." };
    if (
      typeof revokeKeys !== "boolean" ||
      (revokeKeys && status !== "deactivated")
    )
      return {
        status: "error",
        message: "Keys can only be revoked while deactivating a user.",
      };

    const result = await identity.setUserStatus(userId, status, { revokeKeys });
    if (!result.ok) return { status: "error", message: failureText(result) };
    refresh();
    if (status === "active")
      return { status: "ok", message: `${result.data.email} is active again.` };
    return {
      status: "ok",
      message: revokeKeys
        ? `${result.data.email} is deactivated and signed out. ${plural(result.data.keys_revoked, "SDK key", "SDK keys")} they created ${result.data.keys_revoked === 1 ? "was" : "were"} revoked.`
        : `${result.data.email} is deactivated and signed out. The SDK keys they created still work.`,
    };
  }

  /** Ends every session of the user now; their password and any pending reset link stay. */
  async function revokeUserSessions(userId: string): Promise<AdminResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(userId)) return { status: "error", message: NOT_FOUND };

    const result = await identity.revokeUserSessions(userId);
    if (!result.ok) return { status: "error", message: failureText(result) };
    return {
      status: "ok",
      message: `${result.data.email} is signed out everywhere (${plural(result.data.sessions_revoked, "session", "sessions")} ended). Their current password still signs in until they use a reset link.`,
    };
  }

  async function revokeKey(keyId: string): Promise<AdminResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(keyId)) return { status: "error", message: NOT_FOUND };

    const result = await identity.revokeAnyKey(keyId);
    if (!result.ok) {
      // The key may have been revoked or removed elsewhere, so the list is out of date.
      if (result.kind === "not_found") refresh();
      return { status: "error", message: failureText(result) };
    }
    refresh();
    return {
      status: "ok",
      message: `Key “${result.data.name}” was revoked.`,
    };
  }

  async function createPasswordReset(userId: string): Promise<LinkResult> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(userId)) return { status: "error", message: NOT_FOUND };
    // Resolved before the worker call: a reset issued without a usable origin could not be
    // delivered, and its token would be lost.
    const origin = await linkOrigin();
    if (!origin.ok) return { status: "error", message: origin.message };

    const result = await identity.createPasswordReset(userId);
    if (!result.ok) return { status: "error", message: failureText(result) };
    return {
      status: "ok",
      link: resetUrl(origin.origin, result.data.token),
      expiresAt: result.data.expires_at,
      email: result.data.email,
    };
  }

  async function createInvite(
    enterpriseId: string,
    _previous: InviteState,
    form: FormData,
  ): Promise<InviteState> {
    const denied = await refusal();
    if (denied) return { status: "error", message: denied };
    if (!isUuid(enterpriseId)) return { status: "error", message: NOT_FOUND };

    const email = text(form, "email");
    if (
      characterCount(email) < INVITE_EMAIL_MIN_LENGTH ||
      characterCount(email) > INVITE_EMAIL_MAX_LENGTH ||
      !EMAIL_SHAPE.test(email)
    )
      return {
        status: "error",
        field: "email",
        email,
        message: "Enter the invitee's email address, such as name@company.com.",
      };
    const origin = await linkOrigin();
    if (!origin.ok) return { status: "error", email, message: origin.message };

    // The enterprise is the page's, and the role is always member: platform admins are
    // created from the command line, never invited from this form.
    const result = await identity.createInvite({
      email,
      role: "enterprise_member",
      enterprise_id: enterpriseId,
    });
    if (!result.ok)
      return { status: "error", email, message: failureText(result) };
    return {
      status: "ok",
      link: inviteUrl(origin.origin, result.data.token),
      expiresAt: result.data.expires_at,
      email: result.data.email,
    };
  }

  return {
    createEnterpriseWithProfile,
    saveEnterpriseProfile,
    setEnterpriseStatus,
    setUserStatus,
    revokeUserSessions,
    revokeKey,
    createPasswordReset,
    createInvite,
  };
}
