import type {
  EnterpriseRef,
  IdentityResult,
  Me,
  UserOut,
} from "./identity-api";
import { SESSION_REASON } from "./proxy-core";
import { safeNextPath, type WebAuthMode } from "./web-auth";

// Session resolution and the page guards, with the cookie, worker call and Next.js
// navigation passed in so tests can drive them. `session.ts` binds the real ones.

export type Session = {
  /** The worker session token; empty for the synthetic session used when web auth is off. */
  token: string;
  user: UserOut;
  enterprise: EnterpriseRef | null;
};

/** The worker could not answer who the session belongs to; not the same as being signed out. */
export class WorkerUnavailableError extends Error {
  constructor(detail: string) {
    super(`The sign-in service is unavailable: ${detail}`);
    this.name = "WorkerUnavailableError";
  }
}

/**
 * The worker refused the session because the account's enterprise is suspended (or the user
 * deactivated). The guards send this to a login page that says so, rather than a bare sign-in.
 */
export class AccountSuspendedError extends Error {
  constructor() {
    super("This account or its enterprise is suspended.");
    this.name = "AccountSuspendedError";
  }
}

/** Platform admin for local development with `AGENTWATCH_WEB_AUTH=off`; matches no stored user. */
export const LOCAL_DEV_SESSION: Session = Object.freeze({
  token: "",
  user: Object.freeze({
    user_id: "00000000-0000-4000-8000-000000000000",
    email: "local-development@agentwatch.invalid",
    role: "platform_admin",
    status: "active",
  } as const),
  enterprise: null,
});

export async function resolveSession({
  mode,
  readToken,
  me,
  warnOffMode = () => {},
}: {
  mode: WebAuthMode;
  readToken: () => Promise<string | null>;
  me: (token: string) => Promise<IdentityResult<Me>>;
  /** Logs once that web auth is off; called when the synthetic session is used. */
  warnOffMode?: () => void;
}): Promise<Session | null> {
  if (mode === "off") {
    warnOffMode();
    return LOCAL_DEV_SESSION;
  }
  const token = await readToken();
  if (!token) return null;
  const result = await me(token);
  if (result.ok) return { token, ...result.data };
  // An expired or revoked session is a sign-out; a refused one (403: suspended enterprise)
  // is told apart so the user learns why; an unreachable worker is neither.
  if (result.kind === "unauthenticated") return null;
  if (result.kind === "forbidden") throw new AccountSuspendedError();
  throw new WorkerUnavailableError(result.message);
}

export function createGuards({
  getSession,
  redirect,
  notFound,
  authMode = () => "required",
}: {
  getSession: () => Promise<Session | null>;
  redirect: (url: string) => never;
  notFound: () => never;
  /** The web auth mode; `requireIdentityAdmin` refuses when it is `off`. */
  authMode?: () => WebAuthMode;
}) {
  /** The signed-in session, or a redirect to sign in that returns to `nextPath` afterwards. */
  async function requireSession(nextPath?: string): Promise<Session> {
    let session: Session | null;
    try {
      session = await getSession();
    } catch (error) {
      if (error instanceof AccountSuspendedError)
        return redirect(`/login?reason=${SESSION_REASON.suspended}`);
      throw error;
    }
    if (session) return session;
    const next = safeNextPath(nextPath);
    return redirect(
      next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`,
    );
  }
  /** Platform admins only; a member gets 404 so the admin area's existence is not confirmed. */
  async function requireAdmin(nextPath?: string): Promise<Session> {
    const session = await requireSession(nextPath);
    if (session.user.role !== "platform_admin") return notFound();
    return session;
  }
  /**
   * A signed-in platform admin, for pages that call the worker's identity routes (the admin
   * area). With web auth `off` there is no account: the synthetic session is not a worker
   * user and the worker refuses it, so these pages answer 404 instead of failing on every call.
   */
  async function requireIdentityAdmin(nextPath?: string): Promise<Session> {
    if (authMode() === "off") return notFound();
    return requireAdmin(nextPath);
  }
  /** Enterprise members only; an admin is sent to the admin area instead. */
  async function requireMember(nextPath?: string): Promise<Session> {
    const session = await requireSession(nextPath);
    if (session.user.role === "platform_admin") return redirect("/admin");
    return session;
  }
  return { requireSession, requireAdmin, requireIdentityAdmin, requireMember };
}
