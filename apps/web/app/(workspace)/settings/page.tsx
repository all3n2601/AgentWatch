import type { Metadata } from "next";
import { Suspense } from "react";
import { AccountPanel } from "@/components/pages/settings/account-panel";
import { AdminPageMarker } from "@/components/shell/admin-page-marker";
import { ChangePasswordForm } from "@/components/pages/settings/change-password-form";
import {
  KeyManager,
  KeyManagerSkeleton,
} from "@/components/pages/settings/key-manager";
import {
  SdkPanel,
  SdkPanelSkeleton,
} from "@/components/pages/settings/sdk-panel";
import { ACCOUNT_TABS } from "@/components/pages/settings/sections";
import type {
  AccountTab,
  SettingsConnection,
} from "@/components/pages/settings/settings-form";
import { SettingsPage } from "@/components/pages/settings/settings-page";
import { accountDetails } from "@/lib/account-summary";
import { apiUrl } from "@/lib/experiments";
import { sessionIdentityApi } from "@/lib/identity-server";
import { insightConfig } from "@/lib/insights";
import { loadOwnKeysWith } from "@/lib/own-keys";
import { requirePageSession } from "@/lib/page-guards";
import { configuredSdkApiAddress } from "@/lib/sdk-api-address";
import { readConfiguredSdkWheel } from "@/lib/sdk-wheel";
import type { Session } from "@/lib/session";
import {
  checkApiReadiness,
  displayServiceUrl,
  insightsStatus,
} from "@/lib/settings-page";
import { webAuthMode } from "@/lib/web-auth";
import { workerFetch } from "@/lib/worker-fetch";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Settings",
  description: "Display preferences, your account and the data connection",
};

/**
 * Reads the connection and insights configuration on the server and passes
 * the browser only what is safe to show: the API URL without credentials, its
 * readiness, and whether insights are on with which model. Platform admins only.
 */
async function loadConnection(): Promise<SettingsConnection> {
  const configured = apiUrl();
  const shown = displayServiceUrl(configured);
  return {
    apiUrl: shown,
    readiness: shown ? await checkApiReadiness(configured, workerFetch) : null,
    checkedAt: new Date().toISOString(),
    insights: insightsStatus(insightConfig(process.env)),
  };
}

/** Reads the enterprise's keys, so the page shell can render while they load. */
async function OwnKeyManager() {
  return <KeyManager keys={await loadOwnKeysWith(sessionIdentityApi())} />;
}

/** Reads the SDK wheel and checks it against its manifest, so the tab shows only a verified file. */
async function SdkDownload() {
  return (
    <SdkPanel
      wheel={await readConfiguredSdkWheel()}
      apiAddress={configuredSdkApiAddress()}
    />
  );
}

function memberTabs(session: Session): AccountTab[] {
  const [account, keys, sdk] = ACCOUNT_TABS;
  return [
    {
      ...account,
      content: (
        <>
          <AccountPanel account={accountDetails(session)} />
          <ChangePasswordForm />
        </>
      ),
    },
    {
      ...keys,
      content: (
        <Suspense fallback={<KeyManagerSkeleton />}>
          <OwnKeyManager />
        </Suspense>
      ),
    },
    {
      ...sdk,
      content: (
        <Suspense fallback={<SdkPanelSkeleton />}>
          <SdkDownload />
        </Suspense>
      ),
    },
  ];
}

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ view?: string | string[] }>;
}) {
  const session = await requirePageSession();
  const { view } = await searchParams;
  const initialTab = typeof view === "string" ? view : undefined;
  if (session.user.role === "platform_admin")
    return (
      <>
        <AdminPageMarker />
        <SettingsPage
          connection={await loadConnection()}
          initialTab={initialTab}
          adminAreaAvailable={webAuthMode() === "required"}
        />
      </>
    );
  // A member sees no API URL, readiness or model: those describe platform infrastructure.
  return (
    <SettingsPage
      connection={null}
      accountTabs={memberTabs(session)}
      initialTab={initialTab}
    />
  );
}
