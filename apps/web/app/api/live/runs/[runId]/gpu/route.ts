import { isLiveRunId } from "@/lib/live-api";
import { loadGpuEvidence } from "@/lib/live-feed";
import { guardedRoute } from "@/lib/route-guard";
export const dynamic = "force-dynamic";

/**
 * The local A01 nvidia-smi diagnostic for a live run, or why there is none. The diagnostic is
 * a file on this host's disk that names a local directory and belongs to the platform's own
 * runs, so an enterprise member is told it does not apply instead of reading it.
 */
export const GET = guardedRoute(
  "session",
  async (
    _request: Request,
    context: { params: Promise<{ runId: string }> },
    session,
  ) => {
    const { runId } = await context.params;
    if (!isLiveRunId(runId))
      return Response.json({ error: "Invalid live run ID" }, { status: 400 });
    if (session.user.role !== "platform_admin")
      return Response.json(
        {
          missing: "The local GPU diagnostic is not available to this account.",
        },
        { headers: { "Cache-Control": "no-store" } },
      );
    return Response.json(await loadGpuEvidence(runId), {
      headers: { "Cache-Control": "no-store" },
    });
  },
);
