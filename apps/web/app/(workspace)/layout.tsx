import { headers } from "next/headers";
import type { ReactNode } from "react";
import { SessionUnavailable } from "@/components/auth/session-unavailable";
import { WorkspaceFrame } from "@/components/shell/app-shell";
import { summarizeAccount } from "@/lib/account-summary";
import { NEXT_PATH_HEADER } from "@/lib/proxy-core";
import { requireSession, WorkerUnavailableError } from "@/lib/session";
import { webAuthMode } from "@/lib/web-auth";

/**
 * Every workspace page shares this layout, so the header and sidebar are
 * rendered once and stay put while pages change. It is also the sign-in gate:
 * a visitor without a valid session is sent to `/login` and returns to the page
 * they asked for afterward (`proxy.ts` records that path in a request header).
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
  return (
    <WorkspaceFrame
      account={summarizeAccount(session, {
        canSignOut: webAuthMode() === "required",
      })}
    >
      {children}
    </WorkspaceFrame>
  );
}
