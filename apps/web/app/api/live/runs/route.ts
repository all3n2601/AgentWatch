import {
  ENTERPRISE_PARAM,
  enterpriseScopeFor,
  isMalformedEnterpriseScope,
} from "@/lib/enterprise-scope";
import { serverLiveApi } from "@/lib/experiments";
import { failureStatus, parseListQuery } from "@/lib/live-api";
import { guardedRoute } from "@/lib/route-guard";
export const dynamic = "force-dynamic";

/**
 * One page of live runs from the B01 read API, validated before it reaches the browser.
 * `q`, repeated `state` and `include_counts=true` are passed to the worker, which filters and
 * counts across the caller's whole scope (`lib/live-api.ts` `LiveRunListFilter`).
 * A platform admin may narrow it with `?enterprise=<uuid|unassigned>`; a member is pinned to
 * their own enterprise by the worker, so their value is neither validated nor forwarded.
 */
export const GET = guardedRoute(
  "session",
  async (request: Request, _context: unknown, session) => {
    const params = new URL(request.url).searchParams;
    const query = parseListQuery(params);
    if (!query.success)
      return Response.json(
        { error: "Invalid history cursor or run filter" },
        { status: 400 },
      );
    const requested = params.get(ENTERPRISE_PARAM);
    if (
      session.user.role === "platform_admin" &&
      isMalformedEnterpriseScope(requested)
    )
      return Response.json(
        { error: "Invalid enterprise filter" },
        { status: 400 },
      );
    const result = await serverLiveApi(
      enterpriseScopeFor(session.user.role, requested),
    ).runPage(query.data.before, undefined, query.data.filter);
    if (!result.ok)
      return Response.json(
        { error: result.message, kind: result.kind },
        { status: failureStatus[result.kind] },
      );
    return Response.json(result.data, {
      headers: { "Cache-Control": "no-store" },
    });
  },
);
