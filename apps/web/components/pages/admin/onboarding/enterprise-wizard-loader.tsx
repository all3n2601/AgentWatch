"use client";

import dynamic from "next/dynamic";
import { SectionLoading } from "../admin-section";

/**
 * The flow reads its saved draft from browser storage when it first renders, so it is loaded
 * without server rendering: the server would draw an empty draft and the browser a restored one.
 */
const EnterpriseWizard = dynamic(
  () => import("./enterprise-wizard").then((module) => module.EnterpriseWizard),
  {
    ssr: false,
    loading: () => <SectionLoading label="Loading the new-enterprise flow" />,
  },
);

export function EnterpriseWizardLoader() {
  return <EnterpriseWizard />;
}
