import Link from "next/link";
import { ShieldCheck } from "lucide-react";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { ADMIN_PATHS } from "@/lib/routes";
import {
  SettingsForm,
  type AccountTab,
  type SettingsConnection,
} from "./settings-form";

/**
 * Workspace settings, one tab per section so each fits a desktop screen without scrolling.
 * A platform admin sees the display preferences and read-only server status, with a link to
 * the admin area. A member (`connection` null) sees their account and SDK keys instead of
 * the server status, which describes platform infrastructure.
 */
export function SettingsPage({
  connection,
  accountTabs,
  initialTab,
  adminAreaAvailable = true,
}: {
  connection: SettingsConnection | null;
  accountTabs?: readonly AccountTab[];
  initialTab?: string;
  /** False with web auth `off`: the admin pages need a real platform-admin sign-in. */
  adminAreaAvailable?: boolean;
}) {
  const isMember = connection === null;
  return (
    <WorkspacePage>
      <SettingsForm
        connection={connection}
        accountTabs={accountTabs}
        initialTab={initialTab}
        header={
          <PageHeader
            title="Workspace settings"
            description={
              isMember
                ? "Your account, your enterprise's SDK keys, the SDK download and how AgentWatch looks"
                : "Configure how AgentWatch looks, refreshes and connects to evidence"
            }
            info={
              isMember
                ? "Display preferences are saved in this browser. SDK keys belong to your enterprise."
                : "Display preferences are saved in this browser. The connection is checked when the page loads."
            }
            actions={
              isMember ? undefined : adminAreaAvailable ? (
                <Button asChild variant="glass" size="pill">
                  <Link href={ADMIN_PATHS.admin}>
                    <ShieldCheck aria-hidden />
                    Open Admin
                  </Link>
                </Button>
              ) : (
                <p className="max-w-xs text-xs text-ink-muted">
                  Admin pages need a platform-admin sign-in. Web sign-in is off
                  in this local mode, so there is no account to sign in with.
                </p>
              )
            }
          />
        }
      />
    </WorkspacePage>
  );
}
