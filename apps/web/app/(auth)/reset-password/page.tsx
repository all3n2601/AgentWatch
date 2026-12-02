import type { Metadata } from "next";
import { TokenLinkPage } from "@/components/auth/token-link-page";
import { resetPasswordAction } from "@/lib/auth-actions";

export const metadata: Metadata = { title: "Reset your password" };

export default function ResetPasswordPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return (
    <TokenLinkPage
      searchParams={searchParams}
      title="Reset your password"
      description="Choose a new password. Your other sessions are signed out and you will be signed in here."
      incompleteTitle="This reset link is incomplete"
      incompleteHelp="Open the full link your administrator sent, or ask them to issue a new one."
      submitLabel="Reset password and sign in"
      pendingLabel="Resetting your password"
      action={resetPasswordAction}
    />
  );
}
