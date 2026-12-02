import type {
  EnterpriseRef,
  IdentityResult,
  Me,
  UserOut,
} from "./identity-api";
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
  // An expired, revoked or deactivated session is a sign-out; an unreachable worker is not.
  if (result.kind === "unauthenticated" || result.kind === "forbidden")
    return null;
  throw new WorkerUnavailableError(result.message);
}

export function createGuards({
  getSession,
  redirect,
  notFound,
}: {
  getSession: () => Promise<Session | null>;
  redirect: (url: string) => never;
  notFound: () => never;
}) {
  /** The signed-in session, or a redirect to sign in that returns to `nextPath` afterwards. */
  async function requireSession(nextPath?: string): Promise<Session> {
    const session = await getSession();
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
  /** Enterprise members only; an admin is sent to the admin area instead. */
  async function requireMember(nextPath?: string): Promise<Session> {
    const session = await requireSession(nextPath);
    if (session.user.role === "platform_admin") return redirect("/admin");
    return session;
  }
  return { requireSession, requireAdmin, requireMember };
}
