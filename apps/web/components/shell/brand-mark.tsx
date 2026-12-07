import Image from "next/image";
import { cn } from "@/lib/utils";

/** Square icon artwork (64 by 64 viewBox) shown at the default `size-11`, 44 px. */
const ICON_SIZE_PX = 44;

/**
 * The AgentWatch icon. The light artwork (darker green and ink) shows on the light theme and the
 * dark artwork on the dark theme, switched by the `.dark` class like the rest of the app.
 * Decorative: every placement sits next to the visible text "AgentWatch".
 */
export function BrandMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("relative block size-11 shrink-0", className)}
    >
      <Image
        src="/brand/agentwatch-icon-light.svg"
        alt=""
        width={ICON_SIZE_PX}
        height={ICON_SIZE_PX}
        loading="eager"
        className="size-full dark:hidden"
      />
      <Image
        src="/brand/agentwatch-icon-dark.svg"
        alt=""
        width={ICON_SIZE_PX}
        height={ICON_SIZE_PX}
        loading="eager"
        className="hidden size-full dark:block"
      />
    </span>
  );
}
