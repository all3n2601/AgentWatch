import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { TriangleAlert } from "lucide-react";
import { AuthCard } from "@/components/auth/auth-card";
import { LoginForm } from "@/components/auth/login-form";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { SESSION_REASON } from "@/lib/proxy-core";
import { cn } from "@/lib/utils";
import { safeNextPath, webAuthMode } from "@/lib/web-auth";

export const metadata: Metadata = { title: "Sign in" };

const SUSPENDED_MESSAGE =
  "This account or its enterprise is suspended. Contact your administrator.";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

function first(value: string | string[] | undefined) {
  return Array.isArray(value) ? value[0] : value;
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: SearchParams;
}) {
  // With web auth off there is nothing to sign in to.
  if (webAuthMode() === "off") redirect("/");
  const params = await searchParams;
  const suspended = first(params.reason) === SESSION_REASON.suspended;
  return (
    <AuthCard
      title="Sign in"
      description="Open your agent runs and their resource timelines."
      footer="Need an account? Ask your administrator for an invite."
    >
      {suspended && (
        <p
          role="alert"
          className={cn(
            "mb-4 flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
            TONE_SURFACE.warning,
          )}
        >
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{SUSPENDED_MESSAGE}</span>
        </p>
      )}
      <LoginForm next={safeNextPath(first(params.next))} />
    </AuthCard>
  );
}
