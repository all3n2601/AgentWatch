import Link from "next/link";
import { AuthCard } from "@/components/auth/auth-card";
import { SetPasswordForm } from "@/components/auth/set-password-form";
import type { AuthFormState } from "@/lib/auth-actions-core";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const LINK_CLASS =
  "font-medium text-brand-ink underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-brand/40";

/**
 * An invite or reset page: reads the link's token from the URL on the server and keeps it in
 * a hidden field. The token is never rendered as text, and a link without one gets a clear
 * "incomplete" state instead of a form that cannot succeed.
 */
export async function TokenLinkPage({
  searchParams,
  title,
  description,
  incompleteTitle,
  incompleteHelp,
  submitLabel,
  pendingLabel,
  action,
}: {
  searchParams: SearchParams;
  title: string;
  description: string;
  incompleteTitle: string;
  incompleteHelp: string;
  submitLabel: string;
  pendingLabel: string;
  action: (previous: AuthFormState, form: FormData) => Promise<AuthFormState>;
}) {
  const raw = (await searchParams).token;
  const token = (Array.isArray(raw) ? raw[0] : raw)?.trim();
  if (!token)
    return (
      <AuthCard
        title={incompleteTitle}
        description={incompleteHelp}
        footer={
          <Link href="/login" className={LINK_CLASS}>
            Go to sign in
          </Link>
        }
      />
    );
  return (
    <AuthCard
      title={title}
      description={description}
      footer={
        <Link href="/login" className={LINK_CLASS}>
          Back to sign in
        </Link>
      }
    >
      <SetPasswordForm
        action={action}
        submitLabel={submitLabel}
        pendingLabel={pendingLabel}
      >
        <input type="hidden" name="token" value={token} />
      </SetPasswordForm>
    </AuthCard>
  );
}
