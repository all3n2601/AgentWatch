import type { Metadata } from "next";
import { TokenLinkPage } from "@/components/auth/token-link-page";
import { acceptInviteAction } from "@/lib/auth-actions";

export const metadata: Metadata = { title: "Accept your invite" };

export default function AcceptInvitePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return (
    <TokenLinkPage
      searchParams={searchParams}
      title="Accept your invite"
      description="Choose a password to finish setting up your account. You will be signed in afterward."
      incompleteTitle="This invite link is incomplete"
      incompleteHelp="Open the full link from your invitation, or ask your administrator to send a new invite."
      submitLabel="Set password and sign in"
      pendingLabel="Setting up your account"
      action={acceptInviteAction}
    />
  );
}
