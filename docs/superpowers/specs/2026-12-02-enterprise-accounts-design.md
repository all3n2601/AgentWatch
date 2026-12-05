# Enterprise accounts, admin dashboard and SDK download: design

Date: 2026-12-02. Status: PR 1 (the worker) is implemented on `feature/enterprise-identity-worker`
and recorded in [ADR 0016](../../adr/0016-worker-owns-identity-and-tenancy.md); PRs 2 to 4 (web,
SDK, enterprise Home) are not built.

## Intent

AgentWatch today is a single-operator tool: the web app and the ingestion API have no
sign-in, no owner on any run, and the Python SDK is a workspace package that is not
distributed. The owner wants enterprises to use it on their own clusters. An enterprise
signs in, downloads the SDK, records runs from its cluster, and sees its own runs and
models in the same overview the project already shows. The owner (the platform operator)
runs an admin dashboard that creates and controls enterprises.

The reason: enterprises test their agent clusters with AgentWatch, so one enterprise's
evidence must never reach another, and recording must need a credential an operator can
issue and revoke.

## Goals

- Invite-only sign-in. The platform admin invites people; nobody self-registers.
- Two roles: `platform_admin` (the operator, belongs to no enterprise) and
  `enterprise_member` (belongs to exactly one enterprise).
- Platform admin dashboard: create, suspend and reactivate enterprises; invite and
  deactivate their users; see per-enterprise run counts and last-recorded time; revoke
  any SDK key; read an audit log of these actions.
- Enterprise portal: an enterprise member sees only their enterprise's runs (Overview
  "Home", Runs, run detail, Live, Compare), manages their enterprise's SDK keys, and
  downloads the SDK with install instructions.
- Per-enterprise SDK keys. The SDK sends a key; the worker resolves it to an enterprise
  and stores every recorded run under that enterprise.
- Tenant isolation enforced in the worker's store layer, so a missing filter in a web
  route cannot leak data.

## Non-goals

- SSO, MFA, password-reset email delivery, self-service sign-up, billing, per-user
  permissions inside an enterprise. SSO is designed for (identity is one table) but not built.
- Cluster-side tooling beyond the SDK: no hosted agent runner, no sandbox for enterprise
  code. The coding-test subprocess stays a trusted fixture (see `AGENTS.md`).
- Per-enterprise concurrency policies and per-enterprise experiments, quality and dataset
  pages. These stay project-level and platform-admin only in this work.
- Moving history out of the shared database, or a Go control plane.

## Anti-goals (failure even if it "works")

- Any path where one enterprise reads, counts, or infers another's runs, including
  through idempotency keys, run UUID guessing, export downloads or error messages.
- Substituting another run or the newest run for a missing one (`AGENTS.md`); a run
  outside the caller's enterprise looks exactly like a run that does not exist (404).
- Rewriting or deleting existing run history to fit the new schema.
- Plaintext passwords, session tokens or SDK keys at rest, or secrets in logs, tests or fixtures.

## Constraints from the repository

- Shared interfaces change (database, worker HTTP API, SDK, web nav). The PRs must name
  them and their consumers (`AGENTS.md`). Ordered migrations go after `0006` in
  `services/worker/src/agentwatch_worker/migrations/`, transactional, never rewriting
  applied ones; the PostgreSQL integration tests run against `AGENTWATCH_TEST_DATABASE_URL`
  in an isolated schema.
- `apps/web/AGENTS.md`: server-only credentials stay on the server; reuse existing
  components and tokens; verify 360-390, 768, 1280-1440 px and 200% zoom.
- New dependencies only when needed and explained (a password-hashing library is the
  expected one). `.env.example` gets placeholders only.
- An ADR in `docs/adr/` records the decision: the worker owns identity and tenancy.
- Next.js here is a newer major with breaking changes: read the guide in
  `apps/web/node_modules/next/dist/docs/` before writing web code.

## Approaches considered

| | Where identity and tenancy live | Trade-off |
|---|---|---|
| **A (chosen)** | The worker, in the same Postgres as the runs | Isolation sits next to the data and covers every client (web, SDK, agent CLI, attribution, future ML). One migration chain. Costs: security-sensitive code in Python; no SSO or MFA for free. |
| B | Next.js with an auth library; worker trusts a shared secret and tenant header | Less login code, but two sources of truth, and isolation depends on every web route sending the header. SDK keys still need a worker check. |
| C | The Go control plane | It is a 70-line stub and Compose does not run the worker. A third service to operate for no gain. |

The owner asked which is best long term and was given A with this reasoning: the product
sells trustworthy, correctly attributed evidence, so isolation belongs in the store that
holds the evidence, and SSO later is another way to sign in mapped onto the same user table.

## Design

### Data model (migration `0007` and following)

New tables: `enterprises` (id, name, slug, status `active|suspended`, created_at);
`users` (id, email unique case-insensitive, password_hash, role, enterprise_id nullable,
status `active|deactivated`, created_at) with a check that `platform_admin` has no
enterprise and `enterprise_member` has one; `invites` (token hash, email, enterprise,
role, expires_at, accepted_at, created_by); `sessions` (token hash, user, created_at,
expires_at, revoked_at); `api_keys` (id, enterprise_id, name, visible prefix, key hash,
created_by, created_at, last_used_at, revoked_at); `audit_events` (at, actor, enterprise,
action, target, detail; append-only).

Existing tables get a nullable `enterprise_id` column (existing rows keep NULL): `live_runs` and
the legacy `runs` (spans, samples, live_records, attributions and policy links reach the
tenant through `run_id`). `live_runs.request_id` is globally unique today; it becomes
unique per `(enterprise_id, request_id)`, because otherwise an idempotent re-registration
by enterprise B with A's request id would resolve to A's run. Idempotent duplicate
imports and conflicting-identity rejection keep working inside one enterprise.

### Existing history

Rows recorded before this work have `enterprise_id` NULL. They are labelled
"unassigned (recorded before accounts)", are visible only to the platform admin, are
never shown to any enterprise, and are not deleted or rewritten. The platform admin
can later assign a set of them to an enterprise through an explicit, audited action
(not built in the first PR; the NULL state is safe on its own).

### Credentials

- Passwords: memory-hard hash (argon2id via a vetted library), minimum length, no
  composition rules, constant-time compare, a login rate limit, a generic failure message.
- Sessions: random opaque token in an HttpOnly, SameSite=Lax, Secure-in-production
  cookie set by the Next.js server; the worker stores only a hash; idle and absolute
  expiry; logout revokes. State-changing web routes check the origin.
- Invites: single-use random token, hashed at rest, expire after 7 days, shown to the
  platform admin once as a link to copy (no email delivery in this work).
- SDK keys: `aw_live_` + random secret, shown once at creation, stored as a hash plus a
  visible prefix; revocable by the enterprise or the platform admin; `last_used_at`
  updated (coarsely, not on every request). A suspended enterprise's keys and sessions
  stop working at once; its history is kept.
- The first `platform_admin` is created by a one-time CLI command reading a password
  from a prompt or environment variable; there is no default account.

### Worker API

Every `/v1/live/*`, `/v1/runs*`, attribution and policy-read route resolves a principal
from either a session or an SDK key and applies the enterprise scope in the store query
(not in the route). SDK keys can only record and read runs of their enterprise; they
cannot reach admin routes. New routes: sign-in/out, accept invite, current user, admin
(enterprises, users, invites, per-enterprise stats, key revoke, audit log), and
enterprise (own keys: list, create, revoke). Request and response shapes go in
`api/openapi/` with the existing definitions. Unauthenticated access to run data is
refused by default; a local-development switch may keep the old behaviour for
`make demo-*`, off by default and documented (an explicit `AGENTWATCH_AUTH_MODE`
variable; the builder chooses the exact name).

### Principals and route access

Four principals, resolved in the worker on every request:

| Principal | Credential | May do |
|---|---|---|
| Enterprise member | Session cookie (via the Next.js server, which forwards it on every worker call) | Read its enterprise's runs, attribution and exports; manage its enterprise's SDK keys. Nothing else. |
| SDK key | Bearer `aw_live_...` | Record and read runs of its enterprise through the live API only. No admin, policy-write or key-management routes. |
| Platform admin | Session cookie | Everything, across enterprises and the unassigned history. |
| Platform service | A deployment-configured secret (`.env.example` placeholder) | The project's own producers and readers: the agent CLI, demos, CI, the web server's dataset and Overview reads. Its runs belong to no enterprise (unassigned). |

Route rules that follow from this:

- **Concurrency policy:** writes are platform admin or platform service only; an
  enterprise session or key is refused. An enterprise may see the policy link on its own
  run's detail, nothing else about policy.
- **Attribution:** an enterprise member gets attribution for its own runs, computed by
  the same rule baseline the project uses and labelled with method and version. The
  per-run learned-model reading and `model` status object inside the attribution pages of
  its own runs stay visible to that enterprise (a refinement of the earlier "admin-only"
  line, ruling R9). The model status, promotion and evidence-audit routes stay
  project-level and platform-admin only.
- **Legacy `/v1/runs`** (the non-live path used by demos): platform admin and platform
  service only. SDK keys never write there, so the live idempotency fix is the only
  uniqueness change needed; the builder verifies `runs` has no cross-tenant collision.
- **Suspension and revocation take effect on the next request.** A suspended enterprise,
  a deactivated user or a revoked key is refused immediately, including telemetry for a
  run already registered. The run stays exactly as recorded and is shown as unfinished;
  nothing closes it or invents the missing tail. Reactivation lets the same run resume.
- **Audit log:** records sign-in failures and successes, invites, acceptance, enterprise
  and user status changes, key creation and revocation by anyone, and run assignment.
  Readable by the platform admin only.

### Web app

New public pages: `/login`, `/accept-invite`. New admin pages under `/admin`:
enterprises list and detail (users, keys, recent runs, status controls), invites, audit
log. The enterprise portal reuses the existing workspace shell, with a navigation filtered
by role: an enterprise member sees Home, Runs, Live, Compare, and Settings (account,
SDK keys, SDK download); Controls, Experiments, Quality and the design-system page are
project-level and platform-admin only. The platform admin keeps the full navigation and
sees an enterprise selector that scopes Home, Runs and Live to one enterprise or to
"unassigned". Server code attaches the session to worker calls; the browser never sees
a worker credential.

### Enterprise Home ("their own models")

The current Home is built from the versioned research dataset (`loadDatasetSnapshot`),
not from live runs, and live runs carry no model name (`RunCreate` has task, configuration
digest, clocks and resources only). For an enterprise, Home is the same Model Overview
layout fed by that enterprise's recorded live runs, grouped by a new optional `model`
label that the SDK sends at registration (additive and omitted when unset, like
`sampling_interval_seconds`, so older producers and idempotent retries are unchanged).
Runs without a model label are listed as "no model recorded", never guessed. Whatever a
live run cannot supply that the dataset overview shows (for example learned attribution
or held-out evidence) is shown as unavailable, not as zero and not filled from the
dataset. The builder decides how to adapt the overview builder to live runs without
duplicating its calculations.

### SDK download

The Settings page for an enterprise member shows: a pinned SDK version, a download button
(wheel built from `packages/sdk-python` with the repository's build tooling, served by
an authenticated route with its SHA-256 shown), install and "record your first run"
steps, and the key manager. The SDK gains an optional API key (constructor argument,
`AGENTWATCH_API_KEY` environment variable) sent as a bearer credential, and a clear
error on 401/403 that never prints the key. The TypeScript SDK is out of scope. How the
wheel is produced for a deployment (built at release time and stored with the app, versus
built on demand) is left to the builder; it must be reproducible and versioned.

### Order of work (one PR each, merge in this order)

1. Identity and tenancy in the worker: migrations, hashing, sessions, invites, scoped
   store queries, SDK-key check, first-admin command, ADR, OpenAPI. Includes the
   cross-tenant regression tests.
2. Web sign-in, role-aware shell, enterprise Settings with key manager, platform admin
   dashboard.
3. SDK: API key support, `model` label, wheel build and download page.
4. Enterprise Home on live runs.

PR 1 is a prerequisite for the others. Each PR branches from the latest `origin/main`;
none is stacked on unmerged work.

## Known limits (PR 1)

- Global `sequence` values and the cursors built on them let one enterprise infer the other
  enterprises' aggregate registration and telemetry volume. The anti-goal that no enterprise
  can count or infer others' runs is therefore not fully met. Follow-up: opaque per-scope
  cursors, an API and web cursor contract change.
- A suspended enterprise's member cannot log out (`403`); the session works again on
  reactivation.
- Platform admins and the platform service may ingest into and change any enterprise's run.
- `audit_events` is append-only by convention, not by a trigger.
- Password recovery is an admin-issued reset: a platform admin issues a single-use token
  (7 days, copied link, any active user including platform admins) and the user sets a new
  password, which revokes their sessions. There is no self-service recovery and no email
  delivery. The sign-in lockout is not cleared by a reset (it is counted from append-only audit
  rows). Follow-up: an operator CLI to reset the last platform admin when no admin session is
  left.
- The per-email sign-in lockout (10 failures per 15 minutes, counted for unknown emails too) can
  be sustained indefinitely by anyone who can reach the worker, including against every platform
  admin. It blocks new sign-ins, so admin routes are blocked once existing admin sessions expire
  (12 h idle, 7 d absolute); admins with a live session keep access meanwhile. Follow-up: per-source limiting (the web server forwards the
  client address as a trusted service principal) and/or an operator-side unlock command.
- Migration `0007` drops `UNIQUE(request_id)` and two primary keys and cannot be undone in place
  once two enterprises share ids. Rolling the application back removes all authentication and
  tenant scoping, so recovery means restoring a backup taken before upgrading. See ADR 0016 for
  the full list.

## Verification

- Python: Ruff and pytest, including PostgreSQL integration tests in an isolated schema
  and an upgrade test from a database at `0006` with existing runs.
- Cross-tenant tests for every run-reading route: enterprise A cannot read, list,
  export, attribute or re-register enterprise B's runs; a suspended enterprise is refused;
  a revoked key is refused; the same `request_id` in two enterprises yields two runs.
- Web: lint, typecheck, tests, build, and Playwright flows for invite acceptance, sign-in,
  role-filtered navigation, key creation and the SDK download, at the viewports above.
- A real run recorded through the downloaded wheel against the local stack, appearing
  only under its enterprise.
- `docs/project-checklist.md` updated with dates and artifact references; unverified items
  stay open.

## Left to the builder

Library choices (hashing, cookies), exact route names, the auth-mode variable name, table
and index details, session and invite lifetimes within the ranges above, the wheel
packaging mechanism, and how the live-run overview adapter is shaped.

## Decisions made on the owner's behalf (to confirm)

- Two roles only; enterprise members can create and revoke their own enterprise's SDK keys.
- Enterprises do not see Controls, Experiments or Quality in this work.
- Existing history is "unassigned", platform-admin-only, with assignment deferred.
- Invites are copied links, not emails. Password reset by the platform admin is met by an
  admin-issued single-use reset token (`purpose='password_reset'`, migration `0008`), not by a
  new invite: an invite for an existing email is still refused (`409`) (see Known limits).
- Python SDK only.
- A "platform service" principal exists so the agent CLI, demos, CI and the Overview keep
  working; its runs are unassigned. Production refuses unauthenticated access by default.
- Suspension and revocation stop writes at once and leave partial runs shown as unfinished.
- Enterprises get attribution for their own runs, including the per-run learned-model reading
  carried in the attribution page (R9, refined from "learned-model evidence is admin-only");
  the model status, promotion and audit routes remain platform-only.
- Policy writes and legacy `/v1/runs` are platform-only.
