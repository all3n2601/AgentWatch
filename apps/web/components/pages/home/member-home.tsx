import Link from "next/link";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/widgets/state-views";
import { routes } from "@/lib/routes";

/**
 * Home for an enterprise member. The project overview is platform research evidence, so a
 * member never sees it; until their own recorded-run summary exists this says so plainly and
 * points at the pages that already show their runs. It is static, so it has no loading or
 * error state of its own.
 */
export function MemberHome({ enterpriseName }: { enterpriseName: string }) {
  return (
    <WorkspacePage>
      <div className="space-y-4">
        <PageHeader title="Home" scope={enterpriseName} />
        <EmptyState
          title="Your Home will show your recorded runs here"
          detail="A summary of the runs your enterprise has recorded is not available yet. The Runs and Live pages already list them."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button asChild variant="brand-soft" size="pill">
                <Link href={routes.runs()}>Open Runs</Link>
              </Button>
              <Button asChild variant="glass" size="pill">
                <Link href={routes.live()}>Open Live</Link>
              </Button>
            </div>
          }
        />
      </div>
    </WorkspacePage>
  );
}
