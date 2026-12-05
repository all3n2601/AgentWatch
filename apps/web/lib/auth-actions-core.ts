import type { IdentityApi, IdentityFailure, SessionOut } from "./identity-api";
import { characterCount } from "./character-count";
import { safeNextPath, SESSION_COOKIE, sessionCookieOptions } from "./web-auth";

// The logic behind the sign-in, invite, reset and sign-out Server Actions. The identity API,
// cookie jar and redirect are passed in so tests can drive them; `auth-actions.ts` binds the
// real ones. Passwords and tokens are only passed to the worker: never logged, returned or
// put into an error message.

/**
 * The password length the worker enforces for new passwords (api/openapi/identity.json), in code
 * points as the worker counts them (`characterCount`).
 */
export const MIN_NEW_PASSWORD_LENGTH = 12;

/** The shape `useActionState` carries between submissions. */
export type AuthFormState =
  | { status: "idle" }
  | {
      status: "error";
      message: string;
      /** Seconds the worker asked the user to wait, when it said. */
      retryAfterSeconds?: number;
      /** The field the message is about, so the form can mark it invalid; `credentials` is both sign-in fields. */
      field?: "email" | "password" | "confirmPassword" | "credentials";
      /** The submitted email, so the form can refill it. Never a password or token. */
      email?: string;
    };

export type CookieJar = {
  get: (name: string) => string | undefined;
  set: (
    name: string,
    value: string,
    options: ReturnType<typeof sessionCookieOptions>,
  ) => void;
  delete: (name: string) => void;
};

type Identity = Pick<
  IdentityApi,
  "login" | "acceptInvite" | "resetPassword" | "logout"
>;

type Deps = {
  identity: Identity;
  cookies: CookieJar;
  redirect: (location: string) => never;
  now?: () => Date;
  nodeEnv?: () => string | undefined;
  log?: (message: string) => void;
};

const SIGN_IN_UNAVAILABLE =
  "Sign-in is unavailable right now. Try again in a moment.";

function fieldText(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function error(
  message: string,
  extra: Omit<
    Extract<AuthFormState, { status: "error" }>,
    "status" | "message"
  > = {},
): AuthFormState {
  return { status: "error", message, ...extra };
}

function retryText(seconds: number | null) {
  return seconds === null
    ? "Too many attempts. Try again shortly."
    : `Too many attempts. Try again in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`;
}

/**
 * Words a failed worker call for the user. `fallback` is the plain rejection text, and
 * `rejectionField` marks the field(s) it concerns; outages and rate limits mark none.
 */
function failureState(
  failure: IdentityFailure,
  fallback: string,
  {
    email,
    rejectionField,
  }: { email?: string; rejectionField?: "credentials" } = {},
): AuthFormState {
  const echoed = email === undefined ? {} : { email };
  switch (failure.kind) {
    case "rate_limited":
      return error(retryText(failure.retryAfterSeconds), {
        ...echoed,
        ...(failure.retryAfterSeconds !== null && {
          retryAfterSeconds: failure.retryAfterSeconds,
        }),
      });
    case "unavailable":
    case "invalid_response":
      return error(SIGN_IN_UNAVAILABLE, echoed);
    default:
      return error(fallback, {
        ...echoed,
        ...(rejectionField && { field: rejectionField }),
      });
  }
}

export function createAuthActions({
  identity,
  cookies,
  redirect,
  now = () => new Date(),
  nodeEnv = () => process.env.NODE_ENV,
  log = (message) => console.warn(message),
}: Deps) {
  /** Stores the worker's session in the cookie and sends the user to where they were going. */
  function startSession(session: SessionOut, requestedNext: string): never {
    cookies.set(
      SESSION_COOKIE,
      session.session_token,
      sessionCookieOptions(new Date(session.expires_at), {
        now: now(),
        nodeEnv: nodeEnv(),
      }),
    );
    const next = safeNextPath(requestedNext);
    const landing = session.user.role === "platform_admin" ? "/admin" : "/";
    return redirect(next === "/" ? landing : next);
  }

  async function login(
    _previous: AuthFormState,
    form: FormData,
  ): Promise<AuthFormState> {
    const email = fieldText(form, "email").trim();
    const password = fieldText(form, "password");
    if (!email) return error("Enter your email address.", { field: "email" });
    if (!password)
      return error("Enter your password.", { field: "password", email });
    const result = await identity.login(email, password);
    if (!result.ok)
      return failureState(result, "The email or password is incorrect.", {
        email,
        rejectionField: "credentials",
      });
    return startSession(result.data, fieldText(form, "next"));
  }

  /** Invite and reset share one form: a link token and a new password typed twice. */
  function setPasswordAction(
    call: (
      token: string,
      password: string,
    ) => ReturnType<Identity["acceptInvite"]>,
    rejection: string,
  ) {
    return async (
      _previous: AuthFormState,
      form: FormData,
    ): Promise<AuthFormState> => {
      const token = fieldText(form, "token");
      const password = fieldText(form, "password");
      if (!token)
        return error(
          "This link is incomplete. Open the full link you were sent.",
        );
      if (characterCount(password) < MIN_NEW_PASSWORD_LENGTH)
        return error(
          `Use at least ${MIN_NEW_PASSWORD_LENGTH} characters for your password.`,
          { field: "password" },
        );
      if (password !== fieldText(form, "confirmPassword"))
        return error("The two passwords do not match.", {
          field: "confirmPassword",
        });
      const result = await call(token, password);
      if (!result.ok) {
        // The worker's 4xx text (expired link, weak password) never echoes the request.
        if (result.kind === "invalid_request" || result.kind === "conflict")
          return error(result.message || rejection);
        return failureState(result, rejection);
      }
      return startSession(result.data, "/");
    };
  }

  /**
   * Revokes the worker session when it will, and always clears the cookie: a refused or
   * unreachable worker must not leave the browser looking signed in.
   */
  async function logout(): Promise<never> {
    const token = cookies.get(SESSION_COOKIE);
    try {
      if (token) {
        const result = await identity.logout(token);
        if (
          !result.ok &&
          result.kind !== "unauthenticated" &&
          result.kind !== "forbidden"
        )
          log(
            `Sign-out: the worker did not revoke the session (${result.kind}).`,
          );
      }
    } catch {
      log("Sign-out: the worker could not be reached to revoke the session.");
    } finally {
      cookies.delete(SESSION_COOKIE);
    }
    return redirect("/login");
  }

  return {
    login,
    acceptInvite: setPasswordAction(
      identity.acceptInvite,
      "The invite could not be accepted.",
    ),
    resetPassword: setPasswordAction(
      identity.resetPassword,
      "The password could not be reset.",
    ),
    logout,
  };
}
