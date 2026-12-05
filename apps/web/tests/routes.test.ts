import assert from "node:assert/strict";
import test from "node:test";
import nextConfig from "../next.config";
import { ADMIN_PATHS, AUTH_PATHS, routes, SECTION_PATHS } from "../lib/routes";

const RUN = "127d9be5-079e-4122-96fb-d5995bf71752";

test("route builders omit empty query values and encode path segments", () => {
  assert.equal(routes.overview(), "/");
  assert.equal(routes.overview("qwen3:1.7b"), "/?model=qwen3%3A1.7b");
  assert.equal(routes.runs(), "/runs");
  assert.equal(routes.runs({ q: "fix window" }), "/runs?q=fix+window");
  assert.equal(routes.run(RUN), `/runs/${RUN}`);
  assert.equal(routes.run(RUN, "timeline"), `/runs/${RUN}?tab=timeline`);
  assert.equal(routes.run("a/b"), "/runs/a%2Fb");
  assert.equal(routes.compare(RUN), `/compare?run=${RUN}`);
  assert.equal(routes.compare(RUN, RUN), `/compare?run=${RUN}&baseline=${RUN}`);
  assert.equal(routes.live(), "/live");
  assert.equal(routes.liveExport(RUN), `/api/live/runs/${RUN}/export`);
});

test("liveOverview links never reserve a label value and round-trip any label", () => {
  assert.equal(routes.liveOverview(), "/");
  assert.equal(routes.liveOverview({ unlabelled: true }), "/?unlabelled=1");
  // "unlabelled" and "none" are ordinary labels, distinct from the unlabelled flag.
  assert.equal(
    routes.liveOverview({ model: "unlabelled" }),
    "/?model=unlabelled",
  );
  assert.equal(routes.liveOverview({ model: "none" }), "/?model=none");
  assert.equal(
    routes.liveOverview({ unlabelled: true, model: "alpha" }),
    "/?unlabelled=1",
  );
  assert.equal(
    routes.liveOverview({ model: "a", enterprise: "unassigned" }),
    "/?model=a&enterprise=unassigned",
  );
  for (const label of [
    "my model  v2",
    "a&b=c#d",
    "100%+ \u00e9\u65e5\u672c\ud83e\uddea",
    "../x?y",
    " padded ",
  ]) {
    const href = routes.liveOverview({ model: label, enterprise: "e 1" });
    const params = new URL(href, "http://localhost").searchParams;
    assert.equal(params.get("model"), label);
    assert.equal(params.get("enterprise"), "e 1");
    assert.equal(params.get("unlabelled"), null);
  }
});

test("analysis links keep the scope, task and model server, and Home links carry neither", () => {
  assert.equal(routes.analysis(), "/analysis");
  assert.equal(
    routes.analysis({
      enterprise: "unassigned",
      task: "fix a&b",
      server: "vllm",
    }),
    "/analysis?enterprise=unassigned&task=fix+a%26b&server=vllm",
  );
  const params = new URL(
    routes.analysis({ task: "../x?y=1#z" }),
    "http://localhost",
  ).searchParams;
  assert.equal(params.get("task"), "../x?y=1#z");
  assert.equal(params.get("server"), null);
});

test("every section path is a distinct top-level route", () => {
  const paths = Object.values(SECTION_PATHS);
  assert.equal(new Set(paths).size, paths.length);
  for (const path of paths) assert.match(path, /^\/[a-z]*$/);
});

test("admin and sign-in paths are kept apart from the single-segment workspace sections", () => {
  const sections = new Set<string>(Object.values(SECTION_PATHS));
  for (const path of [
    ...Object.values(ADMIN_PATHS),
    ...Object.values(AUTH_PATHS),
  ]) {
    assert.ok(!sections.has(path), path);
    assert.match(path, /^\/[a-z-]+(\/[a-z-]+)*$/);
  }
  assert.equal(ADMIN_PATHS.admin, "/admin");
  assert.equal(AUTH_PATHS.login, "/login");
  assert.equal(routes.adminEnterprise("3f1c"), "/admin/enterprises/3f1c");
  assert.equal(routes.adminEnterprise("a/b"), "/admin/enterprises/a%2Fb");
  assert.equal(ADMIN_PATHS.audit, "/admin/audit");
  assert.equal(routes.adminAudit(), "/admin/audit");
  assert.equal(routes.adminAudit(42), "/admin/audit?before=42");
});

test("legacy pages redirect, with a run id to that run's tab and without one to the replacement", async () => {
  const redirects = await nextConfig.redirects!();
  const find = (source: string, withRun: boolean) =>
    redirects.find((r) => r.source === source && Boolean(r.has) === withRun);

  assert.equal(find("/overview", false)?.destination, "/");
  assert.equal(find("/dataset", false)?.destination, "/quality");
  for (const [source, tab] of [
    ["/traces", "timeline"],
    ["/agents", "agent"],
    ["/resources", "resources"],
  ]) {
    assert.equal(find(source, true)?.destination, `/runs/:run?tab=${tab}`);
    assert.equal(find(source, false)?.destination, "/runs");
  }
  // Temporary, so the targets can still change without browsers caching them.
  assert.ok(redirects.every((r) => r.permanent === false));
  // The run id must be a UUID; anything else falls through to the plain redirect.
  const pattern = new RegExp(
    `^${(find("/traces", true)!.has![0] as { value: string }).value}$`,
  );
  assert.ok(pattern.test(RUN));
  assert.ok(!pattern.test("../../etc"));
});
