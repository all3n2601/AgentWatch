// Local demos only (`FIXTURE_DEV_SESSION=1`, never set by the tests): an in-memory stand-in for the
// worker's concurrency policy API (docs/concurrency-policy.md), so the Controls page has something
// to read and change. The versions are synthetic and reset when this process restarts; nothing here
// is evidence about a real runner. Only the `coding-agent` target exists, as in the worker.

const TARGET = "coding-agent";
const BASE = ["v1", "policies", "concurrency", TARGET] as const;
const MAX_PAGE = 100;

type Limits = { inference_requests?: number; test_jobs?: number };
type Version = {
  target: string;
  version: number;
  action: "baseline" | "set" | "disable" | "restore";
  limits: Limits;
  restored_from: number | null;
  operator: string | null;
  reason: string | null;
  request_id: string | null;
  created_at: string | null;
  controlled_services: Record<
    string,
    { service_id: string; resource_class: string }
  >;
  enforcement_scope: "runner_process";
};
type Reply = { status: number; body: unknown };

const services = (inference: string) => ({
  inference_requests: { service_id: inference, resource_class: "inference" },
  test_jobs: {
    service_id: "agentwatch-agent-runner",
    resource_class: "cpu_sandbox",
  },
});

const baseline = (): Version => ({
  target: TARGET,
  version: 0,
  action: "baseline",
  limits: {},
  restored_from: null,
  operator: null,
  reason: null,
  request_id: null,
  created_at: null,
  controlled_services: services("ollama"),
  enforcement_scope: "runner_process",
});

export function createPolicyFixture() {
  const versions: Version[] = [baseline()];
  const requests = new Map<string, { body: string; version: Version }>();
  const active = () => versions[versions.length - 1];
  const inferenceService = () =>
    active().controlled_services.inference_requests.service_id;

  function history(url: URL): Reply {
    const before = url.searchParams.get("before");
    const limit = Math.min(
      Number(url.searchParams.get("limit") ?? 50) || 50,
      MAX_PAGE,
    );
    const newestFirst = [...versions].reverse();
    const start =
      before === null
        ? 0
        : newestFirst.findIndex((v) => v.version < Number(before));
    const page = start < 0 ? [] : newestFirst.slice(start, start + limit);
    const last = page[page.length - 1];
    return {
      status: 200,
      body: {
        versions: page,
        next_before: last && last.version > 0 ? last.version : null,
      },
    };
  }

  function change(raw: unknown): Reply {
    const body = raw as Record<string, unknown> | null;
    if (
      !body ||
      typeof body.request_id !== "string" ||
      typeof body.expected_version !== "number" ||
      typeof body.operator !== "string" ||
      typeof body.reason !== "string"
    )
      return { status: 422, body: { detail: "Invalid policy change" } };
    const key = JSON.stringify(body);
    const seen = requests.get(body.request_id);
    if (seen)
      return seen.body === key
        ? { status: 200, body: { created: false, policy: seen.version } }
        : {
            status: 409,
            body: { detail: "request_id was used for a different change" },
          };
    if (body.expected_version !== active().version)
      return { status: 409, body: { detail: "stale expected_version" } };
    const limits: Limits =
      body.action === "set"
        ? { ...(body.limits as Limits | undefined) }
        : body.action === "restore"
          ? { ...versions[Number(body.restored_from)]?.limits }
          : {};
    if (body.action === "set" && Object.keys(limits).length === 0)
      return { status: 422, body: { detail: "set needs at least one limit" } };
    if (body.action === "restore" && !versions[Number(body.restored_from)])
      return { status: 422, body: { detail: "restored_from does not exist" } };
    const inference =
      body.action === "set" && typeof body.inference_service === "string"
        ? body.inference_service
        : body.action === "restore"
          ? versions[Number(body.restored_from)].controlled_services
              .inference_requests.service_id
          : inferenceService();
    const next: Version = {
      target: TARGET,
      version: active().version + 1,
      action: body.action as Version["action"],
      limits,
      restored_from:
        body.action === "restore" ? Number(body.restored_from) : null,
      operator: body.operator,
      reason: body.reason,
      request_id: body.request_id,
      created_at: new Date().toISOString(),
      controlled_services: services(inference),
      enforcement_scope: "runner_process",
    };
    versions.push(next);
    requests.set(body.request_id, { body: key, version: next });
    return { status: 201, body: { created: true, policy: next } };
  }

  /** The reply for a policy request, or null when the path is not a policy path. */
  return function serve(
    method: string,
    parts: string[],
    url: URL,
    body: unknown,
  ): Reply | null {
    if (BASE.some((part, i) => parts[i] !== part)) return null;
    if (parts.length === BASE.length && method === "GET")
      return { status: 200, body: active() };
    if (parts.length === BASE.length + 1 && parts[BASE.length] === "versions") {
      if (method === "GET") return history(url);
      if (method === "POST") return change(body);
    }
    return null;
  };
}
