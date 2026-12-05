# Versioned manual concurrency policy (O02)

The worker serves manual concurrency policy at `http://127.0.0.1:8090/v1/policies/concurrency`
and a run's policy history at `/v1/live/runs/{UUID}/policy`. [Policy OpenAPI](../api/openapi/policy.json)
and [live OpenAPI](../api/openapi/live.json) define the shapes. Python models/client methods live
in `agentwatch_sdk` (`policy.py`, `LiveClient.get_policy`, `list_policy_versions`, `change_policy`,
`get_run_policy`); TypeScript types are exported by `@agentwatch/sdk`. The semantics come from the
[optimization contract](optimization-contract.md), `opt-contract-v2`, accepted on 2026-11-25
(#109). O02 implemented its policy rules while the contract was still proposed.

**O02 stores and serves policy; the service enforces nothing.** Agent runner processes enforce it
for their own work (O03, [ADR 0010](adr/0010-runner-process-admission-limits.md)): `run` and
`batch` read the active version and admit model requests and test jobs under its limits, per
process. A stored limit, and a link between a run and a version, are still not evidence that any
request or test job was limited; each run's admission records are.

## Model

- Target: only `coding-agent`. Any other path target returns `404 "Unsupported policy target"`.
- Controls: `inference_requests` and `test_jobs`. A present limit is a strict integer from 1 to
  1024. "No limit" is the key being **absent**. `null`, `0`, negatives, floats, booleans, strings
  and sentinels such as `-1` return `422`.
- Version 0 is the synthesized baseline: `action: "baseline"`, empty limits, and null
  `operator`, `reason`, `request_id` and `created_at`. It has no database row. Stored versions
  start at 1 and are never updated or deleted; the versions table is the append-only audit log.
- Every version records `controlled_services` (`inference_requests` → the model server its
  inference limit names, `ollama` or `vllm`, class `inference`; `test_jobs` →
  `agentwatch-agent-runner`, class `cpu_sandbox`) and `enforcement_scope: "runner_process"`.
  These are stored per row, so a later change to the target definition never rewrites history.
  Per-process resource IDs are unknown when a policy is set; O03 records them per admission.
- A runner applies the inference limit only to model requests sent to the service the version
  names, so a version naming `vllm` limits vLLM runners and leaves Ollama runners unlimited, and
  the reverse. Version 0 names `ollama`
  ([ADR 0015](adr/0015-policy-versions-name-their-inference-service.md)).

## API

| Request | Result |
| --- | --- |
| `GET /v1/policies/concurrency/{target}` | Active version (`PolicyVersion`) |
| `GET /v1/policies/concurrency/{target}/versions?before=&limit=` | Newest first, `limit` 1–100 (default 50); `next_before` is the cursor for the next older page; version 0 closes the final page |
| `POST /v1/policies/concurrency/{target}/versions` | `PolicyChangeResult`: `201` new version, `200` exact retry (`created: false`) |
| `GET /v1/live/runs/{UUID}/policy` | `RunPolicy`: `{run_id, target, applicable, versions}`; `404` for an unknown run or another enterprise's run; `operator`, `reason` and `request_id` are `null` for enterprise members and SDK keys |

The change body is `{request_id, expected_version, action, limits?, restored_from?,
inference_service?, operator, reason}`. `operator` is bounded free text (max 128) and `reason` is required (max 512). A login
system now exists and policy routes are platform-only, but `operator` is still a self-reported
field that is not bound to the authenticated principal.

| Action | Body shape | Resulting limits |
| --- | --- | --- |
| `set` | At least one limit; no `restored_from`; optional `inference_service` (`ollama` or `vllm`) | The supplied limits, on the named service, or the active version's service when omitted |
| `disable` | Neither `limits`, `restored_from` nor `inference_service` | Empty (baseline limits); keeps the active version's service |
| `restore` | `restored_from`; neither `limits` nor `inference_service` | Copied from that earlier version together with the service it named; version 0 is allowed and equals disable on `ollama` |

Restoring creates a new version that references `restored_from`; the earlier row is untouched.
An omitted `inference_service` is not stored in the request body, so clients that predate the
field (added 2026-11-21) send, store and retry identical bodies; an explicit `null` means the
same as omitting it.
A nonexistent `restored_from` returns `422`. The table also enforces that `restored_from` is set
exactly on `restore` rows.

## Idempotency and conflicts

- `request_id` is unique per target. The same id with an identical body returns the original
  version (`200`, `created: false`) even after later versions exist: the idempotency check runs
  before the revision check, so a faithful retry after an uncertain outcome succeeds. The same id
  with a different body returns `409`.
- `expected_version` must equal the active version, otherwise `409` and nothing is written.
  Refresh the active policy before issuing a new command with a new `request_id`.
- Writers are serialized by a transaction-scoped advisory lock, key `730503`. Live run creation
  uses `730502` and migrations `730501`; the lock order is always 730502 then 730503. Only
  coding-agent run registrations take `730503`; other registrations do not wait on policy writes.
- Errors follow B01: `400` unparseable body, `408`/`413` body time/size bounds (shared with live
  writes), `409` conflict, `422` validation (without echoing the body), `503` database
  unavailable or lock/statement timeout, `500` unexpected storage failure.

## Run links mean "active while open"

When a coding-agent live run is registered, the active version is linked to it in the same
transaction. When a new version is created it is linked to every run still `queued` or `running`.
Terminal runs are never linked to later versions. A run's policy history is its link rows in
version order. This records which policy was *active while the run was open*; it does **not** say
the runner applied it. Per-step application is O03's evidence.

- A run is a coding-agent run if and only if a registered resource has `service_id`
  `agentwatch-agent-runner`. Other runs (overhead, CPU demo, other producers) get no links and
  report `applicable: false` with an empty list, never a fabricated baseline.
- Runs registered before migration `0004` report `applicable: true` with an **empty** versions
  list. Their pre-policy history is unknown, not baseline. The dashboard shows
  "No recorded policy (registered before policy tracking)". If such a run is still queued or
  running when a new version is created, that version is linked to it as usual.
- A missing policy service must never be displayed as "no limits"; the dashboard shows an error
  instead.

## Dashboard

The Controls page (`apps/web/components/pages/controls/controls-page.tsx`, with the editor in
`apps/web/components/concurrency-controls.tsx`) is built from the glass components
(`FieldRow`, `KeyValueList`, `AlertBanner`, `StatusBadge`; see `docs/design-system.md`). It
shows the active limits, a form (two optional limits, operator, reason), disable,
restore-per-row and history, and states that each agent runner process enforces the policy for
its own work, not globally. Empty limits read "No limits"; only version 0 adds "(baseline)", so
a `disable` version is not mislabelled.

- The limit inputs start from the active limits, so a `set` keeps a control the operator did
  not change. The form previews the change per control and refuses a `set` equal to the
  active limits. Disable and restore ask for confirmation.
- An "Inference service" choice (Ollama or vLLM, `SegmentedControl`) starts from the active
  version's service and is sent with every `set`; changing only the service is a change. Limit
  text names the service of an inference limit ("Inference: 1 on vLLM"). A version naming a
  service the page cannot offer shows that ID, and a `set` then omits `inference_service`, so
  the service keeps it.
- A `409` is reported as a stale `expected_version` or a reused `request_id`. The service has
  no error code, so the page matches its `detail` text; anything else is a generic conflict.
  After a conflict or a stored change the page reads the policy again.
- An unconfirmed change (timeout, `503`, invalid response) shows "Not confirmed" and offers
  Retry with the same `request_id`; validation errors show "Not saved" without Retry.
- The page shows when the policy was last read and a Read again button. A read whose active
  version is not the newest history entry (a change stored between the route's two calls) is
  shown as a stale read, and changes are paused until it is read again.
- "Limits applied by runners" is shown as not recorded: admission records stay in each
  runner's local evidence and no API serves them.

Server-side proxy routes under `apps/web/app/api/policies/concurrency` and
`apps/web/app/api/live/runs/[runId]/policy` validate with zod. A live run's Live status tab (on
`/live` and `/runs/UUID?tab=status`) lists, for that run's UUID, the versions active while the
run was open with their limits, the limits its runner applied (not recorded, or not applicable
for a run without an agent runner), and the current policy. Saved runs record no policy, so
Compare shows the policy as unknown, never as a match. Browser coverage is in
`apps/web/e2e/concurrency-controls.spec.ts` and `apps/web/e2e/run-policy.spec.ts`.

## Migration, recovery and verification

Startup applies ordered `0004_concurrency_policy.sql` under the existing migration locking and
transactionality. It is additive: two new tables, `concurrency_policy_versions` and
`live_run_policy_links`. No existing table is rewritten and no seed row is inserted (version 0 is
synthesized). Links carry no foreign key on `(target, version)` for that reason. Back up before
deployment. A failed migration transaction rolls back; repair its cause and restart.

Application rollback: the old application ignores the new tables, so retain them and the migration
record. Dropping them is only appropriate before any consumer depends on them: drop
`live_run_policy_links`, then `concurrency_policy_versions`, and delete the
`0004_concurrency_policy.sql` row from `schema_migrations`. Do not do this once O03 has recorded
admissions that reference policy versions, and never rewrite the applied migration file.

Run `AGENTWATCH_TEST_DATABASE_URL=<dedicated test database> uv run pytest` and `pnpm test`.
Coverage lives in `services/worker/tests/test_policy_contracts.py`, `test_policy_store.py` and
`test_policy_api.py` (isolated schemas: invalid limits, unsupported target, conflicts, idempotent
retries, disable/restore, concurrent writers, per-run links, terminal runs, populated-0003
upgrade, rollback) and `apps/web/tests/policy-api.test.ts`. Regenerate contracts and types with
`uv run python -m agentwatch_worker.export_live_contracts`; drift is regression-tested.

## Handoff

- **Akshayaa (O03), done in ADR 0010:** the runner reads the active policy with
  `LiveClient.get_policy`, admits per runner process, and records the applied version, limit and
  the step's resource and service IDs on every admission in its own evidence. Lowering a limit
  affects future admissions only.
- **Meghana (O05):** restyle the Controls screen and build comparisons on `PolicyVersion` /
  `RunPolicy`; keep the "active while open" link wording (a link is not enforcement evidence),
  the per-process enforcement scope and the unknown-history state.
- **Akshay (O04):** versions are immutable, carry `request_id`, `created_at` and
  `controlled_services`, and link to runs by UUID; use them for manifest policy lineage.
