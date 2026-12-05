"use client";

import { LogOut, UserRound } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useFormStatus } from "react-dom";
import { Badge } from "@/components/ui/badge";
import { logoutAction } from "@/lib/auth-actions";
import type { AccountSummary } from "@/lib/account-summary";

/** The signed-in user's menu in the top bar: who they are, their enterprise and role, sign out. */
export function UserMenu({
  email,
  scope,
  roleLabel,
  canSignOut,
}: AccountSummary) {
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger
        aria-label={`Account menu for ${email}`}
        className="glass-raised flex size-11 items-center justify-center rounded-full text-ink transition-colors outline-none hover:bg-glass focus-visible:ring-[3px] focus-visible:ring-brand/40"
      >
        <UserRound className="size-5" aria-hidden />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={8}
          collisionPadding={12}
          className="z-50 w-72 max-w-[calc(100vw-1.5rem)] rounded-2xl border border-line bg-surface p-4 text-ink shadow-panel"
        >
          <div className="space-y-1.5">
            <p className="text-sm font-medium [overflow-wrap:anywhere]">
              {email}
            </p>
            <p className="text-sm text-ink-muted [overflow-wrap:anywhere]">
              {scope}
            </p>
            <Badge variant="outline" className="text-ink-muted">
              {roleLabel}
            </Badge>
          </div>
          <DropdownMenu.Separator className="my-3 h-px bg-line" />
          {canSignOut ? (
            <form action={logoutAction}>
              <SignOutButton />
            </form>
          ) : (
            <p className="text-xs text-ink-muted">
              Web sign-in is off for local development, so there is no session
              to end.
            </p>
          )}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

/**
 * The item keeps the menu open on select (`preventDefault`): closing it would unmount the
 * form before the browser submits it. The page navigates away when sign-out finishes.
 */
function SignOutButton() {
  const { pending } = useFormStatus();
  return (
    <DropdownMenu.Item asChild onSelect={(event) => event.preventDefault()}>
      <button
        type="submit"
        disabled={pending}
        className="flex h-11 w-full cursor-pointer items-center gap-2 rounded-xl px-3 text-sm font-medium text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 disabled:opacity-60 data-[highlighted]:bg-glass-inset"
      >
        <LogOut className="size-4" aria-hidden />
        {pending ? "Signing out" : "Sign out"}
      </button>
    </DropdownMenu.Item>
  );
}
