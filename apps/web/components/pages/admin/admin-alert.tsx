import * as React from "react";
import { CircleCheck, TriangleAlert } from "lucide-react";
import { TONE_SURFACE } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

/** An inline error or success message; the icon and text carry the meaning, not colour. */
export function AdminAlert({
  tone = "danger",
  id,
  role,
  children,
}: {
  tone?: "danger" | "success" | "warning";
  id?: string;
  role?: "alert" | "status";
  children: React.ReactNode;
}) {
  const Icon = tone === "success" ? CircleCheck : TriangleAlert;
  return (
    <p
      id={id}
      role={role}
      className={cn(
        "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
        TONE_SURFACE[tone],
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </p>
  );
}
