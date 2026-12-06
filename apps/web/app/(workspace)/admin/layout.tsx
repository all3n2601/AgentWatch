import type { ReactNode } from "react";
import { AdminPageMarker } from "@/components/shell/admin-page-marker";

/** Marks every page under `/admin` as a platform-admin page, so it is drawn at the admin scale. */
export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <AdminPageMarker />
      {children}
    </>
  );
}
