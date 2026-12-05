"use client";

import { ServerCrash } from "lucide-react";
import { AuthCard } from "@/components/auth/auth-card";
import { Button } from "@/components/ui/button";

/**
 * Shown when the worker cannot say who is signed in. The session is left as it is: it is not
 * known to be valid or expired, so the text makes no claim either way, and reloading once the
 * service answers returns the user to the page they were on.
 */
export function SessionUnavailable() {
  return (
    <main
      id="main"
      className="aw-canvas flex min-h-dvh items-center justify-center px-4 py-8"
    >
      <AuthCard
        title="Sign-in is unavailable"
        description="We could not check your session just now. Try again in a moment."
      >
        <div role="status" className="flex flex-col gap-4">
          <ServerCrash className="size-8 text-danger" aria-hidden />
          <Button
            type="button"
            variant="brand"
            size="pill"
            className="w-full"
            onClick={() => window.location.reload()}
          >
            Try again
          </Button>
        </div>
      </AuthCard>
    </main>
  );
}
