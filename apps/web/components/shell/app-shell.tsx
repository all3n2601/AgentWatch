import * as React from "react";
import { PolicyAccessProvider } from "@/components/policy-access";
import { EnterpriseSelector } from "@/components/shell/enterprise-selector";
import { MemberAssistant } from "@/components/shell/member-assistant";
import { NavRail } from "@/components/shell/nav-rail";
import { navigationFor } from "@/components/shell/navigation";
import { TopBar } from "@/components/shell/top-bar";
import { WorkspacePreferences } from "@/components/shell/workspace-preferences";
import type { AccountSummary } from "@/lib/account-summary";
import type { EnterpriseChoice } from "@/lib/enterprise-scope";
import type { Role } from "@/lib/identity-api";
import type { WebAuthMode } from "@/lib/web-auth";
import { cn } from "@/lib/utils";

/**
 * The persistent workspace frame, rendered once by `app/(workspace)/layout.tsx`:
 * header and sidebar stay mounted while pages change, so the sidebar never
 * moves or resizes between pages. On `fit` screens (≥ 1280×760) the frame
 * fills the viewport and pages lay out inside it without page scroll; below
 * that the document scrolls.
 */
export function WorkspaceFrame({
  children,
  account,
  role,
  enterprises,
  webAuth,
  memberAssistant,
}: {
  children: React.ReactNode;
  account?: AccountSummary;
  /** Decides which pages the sidebar lists; the pages themselves also check the role. */
  role: Role;
  /** A platform admin's enterprise filter choices; null when unreadable, unused for members. */
  enterprises: readonly EnterpriseChoice[] | null;
  /** With web auth `off` there is no account: no Admin item and no enterprise selector. */
  webAuth: WebAuthMode;
  /**
   * An enterprise member's assistant, beside every page: `enabled` says whether the server has an
   * assistant endpoint. Omitted for platform admins, whose pages place their own assistant.
   */
  memberAssistant?: { enabled: boolean };
}) {
  return (
    <div className="aw-canvas min-h-dvh fit:flex fit:h-dvh fit:flex-col fit:overflow-hidden">
      <WorkspacePreferences />
      <a
        href="#main"
        className="glass-raised fixed top-3 left-3 z-50 -translate-y-24 rounded-xl px-4 py-2 text-ink focus:translate-y-0"
      >
        Skip to content
      </a>
      <TopBar
        workspace="Agent Flow Studio"
        account={account}
        actions={
          role === "platform_admin" && webAuth === "required" ? (
            // useSearchParams needs a boundary; the control renders nothing off Runs and Live.
            <React.Suspense fallback={null}>
              <EnterpriseSelector enterprises={enterprises} />
            </React.Suspense>
          ) : undefined
        }
      />
      <div className="flex flex-col gap-4 px-4 pt-4 pb-6 sm:px-6 md:flex-row md:items-start md:gap-6 fit:min-h-0 fit:flex-1 fit:items-stretch fit:pb-3">
        <NavRail
          items={navigationFor(role, webAuth)}
          className="md:sticky md:top-4 md:max-h-[calc(100dvh-2rem)] md:shrink-0 fit:static fit:h-full fit:max-h-none"
        />
        <div
          className={cn(
            "min-w-0 flex-1 fit:h-full fit:min-h-0",
            // With the member assistant the content and the rail share this column: the rail
            // is first in the markup, so below xl it is a bar above the page, and from xl it
            // sits to the right.
            memberAssistant &&
              "flex flex-col gap-4 xl:flex-row xl:gap-6 fit:items-stretch",
          )}
        >
          {memberAssistant && (
            <div className="xl:sticky xl:top-4 xl:order-last xl:self-start fit:static fit:h-full fit:min-h-0 fit:[&>aside]:h-full">
              <MemberAssistant enabled={memberAssistant.enabled} />
            </div>
          )}
          {/* Always fills the column's height: the page inside lays itself out to fit it. */}
          <div className="min-w-0 flex-1 fit:h-full fit:min-h-0">
            <PolicyAccessProvider
              canReadCurrentPolicy={role === "platform_admin"}
            >
              {children}
            </PolicyAccessProvider>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * One page inside the workspace frame: the main column and an optional right
 * rail (usually an AssistantRail). On `fit` screens both fill the frame's
 * height; a page should lay itself out to fit (see `TabbedView`), and main
 * scrolls internally only as a last resort.
 */
export function WorkspacePage({
  rail,
  children,
  className,
  focusable = false,
}: {
  rail?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /**
   * Makes the main column reachable by keyboard. A page with no link or button in it can still
   * overflow and scroll on `fit` screens, and a keyboard user could not then scroll it.
   */
  focusable?: boolean;
}) {
  return (
    // Below xl the rail sits above the content as a collapsed bar, so it never
    // narrows the main column; from xl it moves to the right.
    <div
      className={cn(
        "grid grid-cols-1 items-start gap-4 fit:h-full fit:items-stretch",
        // The rail column and its gap exist only when there is a rail.
        rail && "xl:grid-cols-[minmax(0,1fr)_auto] xl:gap-6",
        className,
      )}
    >
      {rail && (
        <div className="xl:sticky xl:top-4 xl:col-start-2 xl:row-start-1 fit:static fit:h-full fit:min-h-0 fit:[&>aside]:h-full">
          {rail}
        </div>
      )}
      <main
        id="main"
        tabIndex={focusable ? 0 : undefined}
        className={cn(
          "min-w-0 xl:col-start-1 xl:row-start-1 fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:overflow-y-auto",
          // The scrollbar is thin and sits at the window's right edge, not between the cards:
          // main grows into the frame's padding and takes the same padding back inside. A page
          // with a rail keeps its own column edge, because the rail sits there.
          "fit:[scrollbar-color:var(--color-ink-subtle)_transparent] fit:[scrollbar-width:thin]",
          !rail && "fit:-mr-6 fit:-mb-3 fit:pr-6 fit:pb-3",
          focusable &&
            "outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
        )}
      >
        {children}
      </main>
    </div>
  );
}
