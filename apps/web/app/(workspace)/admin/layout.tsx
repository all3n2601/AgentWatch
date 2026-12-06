import type { ReactNode } from "react";

/**
 * Marks every platform-admin page. The stylesheet (app/globals.css) shrinks the spacing, type
 * scale and radii of any screen that contains this marker, shell included. It is hidden and holds
 * no content, so it changes nothing else.
 */
export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <span data-admin-page hidden />
      {children}
    </>
  );
}
