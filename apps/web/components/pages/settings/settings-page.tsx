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
}: {
  connection: SettingsConnection | null;
  accountTabs?: readonly AccountTab[];
  initialTab?: string;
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
                ? "Your account, your enterprise's SDK keys and how AgentWatch looks"
                : "Configure how AgentWatch looks, refreshes and connects to evidence"
            }
            scope={
              isMember
                ? "Display preferences are saved in this browser · SDK keys belong to your enterprise"
                : "Display preferences are saved in this browser · connection checked when the page loads"
            }
            actions={
              isMember ? undefined : (
                <Button asChild variant="glass" size="pill">
                  <Link href={ADMIN_PATHS.admin}>
                    <ShieldCheck aria-hidden />
                    Open Admin
                  </Link>
                </Button>
              )
            }
          />
        }
      />
    </WorkspacePage>
  );
}
