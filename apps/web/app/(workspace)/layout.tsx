import { headers } from "next/headers";
import type { ReactNode } from "react";
import { SessionUnavailable } from "@/components/auth/session-unavailable";
import { WorkspaceFrame } from "@/components/shell/app-shell";
import { summarizeAccount } from "@/lib/account-summary";
import { loadEnterpriseChoices } from "@/lib/enterprise-options";
import { NEXT_PATH_HEADER } from "@/lib/proxy-core";
import { requireSession, WorkerUnavailableError } from "@/lib/session";
import { webAuthMode } from "@/lib/web-auth";

/**
 * Every workspace page shares this layout, so the header and sidebar are
 * rendered once and stay put while pages change. It is also the sign-in gate:
 * a visitor without a valid session is sent to `/login` and returns to the page
 * they asked for afterward (`proxy.ts` records that path in a request header). Layouts do not
 * re-run on client-side navigation, so every page and API route checks the session too.
 */
export default async function WorkspaceLayout({
  children,
}: {
  children: ReactNode;
}) {
  const visited = (await headers()).get(NEXT_PATH_HEADER) ?? undefined;
  let session;
  try {
    session = await requireSession(visited);
  } catch (error) {
    // A redirect is also thrown as an error and must pass through untouched.
    if (error instanceof WorkerUnavailableError) return <SessionUnavailable />;
    throw error;
  }
  const isAdmin = session.user.role === "platform_admin";
  return (
    <WorkspaceFrame
      role={session.user.role}
      enterprises={isAdmin ? await loadEnterpriseChoices() : null}
      account={summarizeAccount(session, {
        canSignOut: webAuthMode() === "required",
      })}
    >
      {children}
    </WorkspaceFrame>
  );
}
