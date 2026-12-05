# Enterprise web sign-in and admin dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sign-in pages, a role-aware workspace shell, an enterprise Settings page with an SDK-key manager, and a platform-admin dashboard, all on the worker identity API from PR 1.

**Architecture:** The Next.js server holds the worker session token in an HttpOnly cookie and attaches it to every worker call through one `workerFetch` wrapper; the browser never sees a worker credential. Every mutation is a Server Action (Next's built-in Origin check is the CSRF defence) that re-checks the session and role itself; `proxy.ts` is only an optimistic redirect. The worker stays the only authority on tenancy. A small worker addition (admin key listing, admin password reset) closes two gaps PR 1 disclosed.

**Tech Stack:** Next.js 16.3 App Router (read `apps/web/node_modules/next/dist/docs/01-app/` first: `proxy.ts` replaces `middleware.ts`, `cookies()` is async, `params`/`searchParams` are Promises), React 19, Tailwind v4 tokens in `app/design-system.css`, zod, `node:test` via `pnpm test`, Playwright; FastAPI/psycopg for the worker part.

**Spec:** `docs/superpowers/specs/2026-12-02-enterprise-accounts-design.md` (sections "Credentials", "Principals and route access", "Web app"; "Known limits" for password recovery). Worker contract: `api/openapi/identity.json`, `services/worker/src/agentwatch_worker/identity_api.py`, ADR 0016.

**Branch:** `feature/enterprise-web-admin`, stacked on the unmerged `feature/enterprise-identity-worker` (PR 1). Merge order: PR 1, then this.

## Global Constraints

- Session cookie name `aw_session`: HttpOnly, SameSite=Lax, `Secure` when `NODE_ENV=production`, `path=/`, `maxAge` from the worker's `expires_at`. Token never in a URL, log, client component prop, or `NEXT_PUBLIC_*` variable.
- `AGENTWATCH_WEB_AUTH` = `required` (default) or `off`. `off` is local development only (matches worker `AGENTWATCH_AUTH_MODE=open`): no sign-in gate, full navigation, and `workerFetch` attaches `AGENTWATCH_SERVICE_TOKEN` when set. `make dev-web` sets `off`.
- `workerFetch` attaches a credential only to URLs under `apiUrl()` (`AGENTWATCH_API_URL`); never to any other origin.
- Roles: `platform_admin` sees everything; `enterprise_member` sees Home, Runs, Live, Compare, Settings only. Controls, Experiments, Quality, Design system and `/admin/*` are platform-admin only, enforced on the server (layout and every Server Action), not only hidden in the nav.
- Invite links are copied links, 7-day expiry, shown to the admin once. SDK key tokens are shown once at creation and never re-fetched.
- Reuse existing primitives in `components/ui/` and tokens; there is no table, dialog or label primitive yet, so use the existing `aw-table`/`aw-dense` classes and add at most a `Label` and a confirm dialog primitive in `components/ui/` if needed. No new dependencies.
- `apps/web/AGENTS.md`: loading, empty, error, success and unavailable states; no double submit; confirm destructive actions; labelled inputs; 44px touch targets; no page-level horizontal overflow; verify 360-390, 768, 1280-1440 px and 200% zoom and record which were checked.
- Passwords: the worker enforces length; the web never logs or echoes them; form fields use `autocomplete` `current-password` / `new-password`.

## Review Focus

- `/login?next=` redirect target: only same-origin relative paths starting with a single `/` are honoured (`//evil.test`, `https://x`, `/\evil` fall back to `/`).
- A member who types `/admin/...` or calls an admin Server Action directly is refused server-side (404 for pages, an error result for actions), with no admin data fetched.
- Invite and reset tokens arrive in a URL: the page sends `Referrer-Policy: no-referrer`, the token is read server-side and not rendered into the HTML beyond the form's hidden field.
- Suspended enterprise or deactivated user: the worker returns 403/401; the web shows a plain message, and sign-out clears the cookie locally even when the worker's logout is refused (known PR 1 gap).
- An expired or revoked session mid-use (worker 401) clears the cookie and redirects to `/login?next=...` rather than showing a broken page.
- Worker unavailable during sign-in or on a page: a distinct "unavailable" state, not "wrong password" and not an empty list.

---

### Task 1: Worker additions: admin key list and admin password reset

**Files:**
- Create: `services/worker/src/agentwatch_worker/migrations/0008_password_reset.sql`
- Modify: `services/worker/src/agentwatch_worker/identity_store.py`, `identity_api.py`, `export_live_contracts.py` if it lists models
- Modify: `api/openapi/identity.json` (regenerate with the repo's export command), `docs/ingestion-api.md`, `docs/adr/0016-worker-owns-identity-and-tenancy.md` (gap 12 / password recovery wording), `docs/superpowers/specs/2026-12-02-enterprise-accounts-design.md` (Known limits)
- Test: `services/worker/tests/test_identity_reset.py`, `test_identity_admin_keys.py` (follow the isolated-schema fixtures in `test_identity_*.py`)

**Interfaces:**
- Produces (store): `IdentityStore.list_keys_for_admin(enterprise_id: UUID) -> list[dict]` is the existing `list_keys`; the admin route reuses it. `IdentityStore.create_password_reset(actor: UUID, user_id: UUID) -> dict` returns `{token, email, expires_at}`; `IdentityStore.reset_password(token: str, password: str) -> dict` returns the same session dict as `accept_invite`.
- Produces (HTTP): `GET /v1/admin/enterprises/{enterprise_id}/keys -> KeyListOut` (404 for an unknown enterprise); `POST /v1/admin/users/{user_id}/password-reset -> InviteOut` (201, `NO_STORE`, 404 unknown user, 409 for a deactivated user); `POST /v1/auth/reset-password {token, password} -> SessionOut` (201; 400 invalid or expired; shares the hashing limiter and the 16 KiB body cap).

- [ ] **Step 1: Write failing tests.** Names and assertions: `test_admin_lists_keys_of_one_enterprise` (admin sees enterprise A's keys with `visible_prefix`, never a secret; a member session gets 403; unknown enterprise 404). `test_reset_issues_single_use_token_and_revokes_sessions` (after `reset_password`, old password fails, all of the user's prior sessions are revoked, the new session works, a second use of the token is 400, audit has `password.reset_requested` and `password.reset`). `test_reset_token_expires_after_7_days`, `test_reset_for_deactivated_user_is_409`, `test_reset_token_is_not_an_invite_token` (an invite token on `/reset-password` and a reset token on `/accept-invite` are both 400). `test_reset_does_not_change_other_enterprise_users` (cross-tenant: resetting user B leaves A's password working).
- [ ] **Step 2: Run them; expect FAIL** (`uv run --package agentwatch-worker pytest services/worker/tests/test_identity_reset.py services/worker/tests/test_identity_admin_keys.py -q` with `AGENTWATCH_TEST_DATABASE_URL` set as in CI).
- [ ] **Step 3: Migration `0008`.** Add `purpose TEXT NOT NULL DEFAULT 'invite' CHECK (purpose IN ('invite','password_reset'))` to `invites` and a nullable `user_id UUID REFERENCES users` for resets. Transactional, no data rewrite. Reuse the invite token hashing, prefix `aw_inv_`, expiry and single-use machinery; `accept_invite` must filter `purpose='invite'`. Add the upgrade test that applies 0007 then 0008 over existing rows.
- [ ] **Step 4: Implement store methods and routes** per Interfaces. `reset_password` runs in one transaction: consume token, set the argon2id hash, revoke every session of the user, mint a new session, write the audit event. Reuse `hash_slot` and `stored` in the route.
- [ ] **Step 5: Docs.** ADR gap list, spec Known limits (password recovery now exists as an admin-issued reset; operator CLI reset for the last platform admin stays a follow-up), `docs/ingestion-api.md`; regenerate `api/openapi/identity.json`.
- [ ] **Step 6: Run the full worker suite and `uv run ruff check .`; expect PASS.** Commit `feature: let platform admins list enterprise keys and issue password resets`.

### Task 2: Web server plumbing: worker fetch, identity client, session

**Files:**
- Create: `apps/web/lib/worker-fetch.ts`, `lib/identity-api.ts`, `lib/session.ts`, `lib/web-auth.ts` (mode parsing, cookie options, `safeNextPath`)
- Modify: `apps/web/next.config.ts` (`ROOT_ENV_KEYS` += `AGENTWATCH_WEB_AUTH`, `AGENTWATCH_SERVICE_TOKEN`), `lib/experiments.ts`, `lib/live-api.ts`, `lib/policy-api.ts`, `lib/settings-page.ts` (default `fetchImpl` becomes `workerFetch`), `.env.example`, root `Makefile` (`dev-web` sets `AGENTWATCH_WEB_AUTH=off`)
- Test: `apps/web/tests/worker-fetch.test.ts`, `identity-api.test.ts`, `web-auth.test.ts`, `session.test.ts`

**Interfaces:**
- Produces: `workerFetch(input: string | URL, init?: RequestInit): Promise<Response>` (server-only; reads the session cookie via `await cookies()`; attaches `Authorization: Bearer <token>` only when the URL starts with `apiUrl()`; in `off` mode attaches the service token if set; never overrides an explicit `Authorization`).
- Produces: `webAuthMode(): "required" | "off"`; `safeNextPath(raw: string | null | undefined): string` (returns `/` unless raw is a single-slash relative path without `\` or `//`); `SESSION_COOKIE = "aw_session"`; `sessionCookieOptions(expiresAt: Date)`.
- Produces: `createIdentityApi(baseUrl: string, fetchImpl?: typeof fetch)` returning typed methods, each `Promise<Result<T>>` with the same `{ok, data} | {ok:false, kind, message}` union as `lib/live-api.ts` (kinds add `unauthenticated`, `forbidden`, `conflict`, `rate_limited` with `retryAfterSeconds`): `login(email, password)`, `acceptInvite(token, password)`, `resetPassword(token, password)`, `logout(token)`, `me(token)`, and the admin and enterprise routes as used by Tasks 5 and 6 (`listEnterprises`, `createEnterprise`, `setEnterpriseStatus`, `listUsers`, `setUserStatus`, `createInvite`, `createPasswordReset`, `listEnterpriseKeys`, `revokeAnyKey`, `audit`, `listOwnKeys`, `createOwnKey`, `revokeOwnKey`). Zod schemas mirror `api/openapi/identity.json`; an unparseable body is `invalid_response`.
- Produces: `getSession(): Promise<{token: string; user: UserOut; enterprise: EnterpriseRef | null} | null>` wrapped in React `cache` (one `me` call per request); on worker 401 returns `null`; on worker unavailable throws a typed `WorkerUnavailableError`. `requireSession()`, `requireAdmin()`, `requireMember()` redirect or `notFound()` as described in Task 3/4 and are the only guards pages and actions call.

- [ ] **Step 1: Failing unit tests.** `safeNextPath`: `/runs?x=1` kept; `//evil.test`, `https://evil.test`, `/\evil`, `javascript:1`, empty, null all return `/`. `workerFetch`: attaches the cookie token to `http://127.0.0.1:8090/...`, does not attach to `https://other.test/...`, does not override an explicit header, attaches the service token in `off` mode only. `createIdentityApi`: maps 401 to `unauthenticated`, 429 with `Retry-After: 30` to `rate_limited` and 30, 409 to `conflict`, connection failure and timeout to `unavailable`, malformed JSON to `invalid_response`; request bodies match the openapi shapes; the password never appears in a thrown message.
- [ ] **Step 2: Run `pnpm --filter @agentwatch/web test`; expect FAIL.** First run `pnpm install --frozen-lockfile` (this worktree has no `node_modules`).
- [ ] **Step 3: Implement the modules per Interfaces.** Timeouts reuse the existing `LIVE_API_TIMEOUT_MS` convention; `cache: "no-store"`.
- [ ] **Step 4: Swap the default `fetchImpl` in the existing clients to `workerFetch`**, keeping injection so existing tests stay unchanged. List every call site changed in the commit message.
- [ ] **Step 5: `pnpm lint`, `pnpm typecheck`, `pnpm test`; expect PASS.** Commit `feature: attach the signed-in session to worker calls from the web server`.

### Task 3: Sign-in pages, proxy and sign-out

**Files:**
- Create: `apps/web/proxy.ts`, `app/(auth)/layout.tsx` (minimal centred layout, no workspace shell, `Referrer-Policy` via `metadata`/headers), `app/(auth)/login/page.tsx`, `app/(auth)/accept-invite/page.tsx`, `app/(auth)/reset-password/page.tsx`, `lib/auth-actions.ts` (`"use server"`: `loginAction`, `acceptInviteAction`, `resetPasswordAction`, `logoutAction`), `components/auth/auth-card.tsx`, `components/auth/password-field.tsx`, `components/shell/user-menu.tsx`
- Modify: `components/shell/top-bar.tsx` (user menu: email, enterprise name, role badge, sign out)
- Test: `tests/auth-actions.test.ts` (action logic with an injected identity API and cookie jar), e2e in Task 7

**Interfaces:**
- Consumes: Task 2 (`createIdentityApi`, `SESSION_COOKIE`, `sessionCookieOptions`, `safeNextPath`, `getSession`).
- Produces: `loginAction(prev: AuthFormState, form: FormData): Promise<AuthFormState>` and the matching invite and reset actions, built for `useActionState`; `AuthFormState = {status: "idle"} | {status: "error"; message: string; retryAfterSeconds?: number}`. On success they set the cookie and `redirect(safeNextPath(next))` (admin default `/admin`, member default `/`). `logoutAction()` calls the worker logout, ignores a 403/401, always deletes the cookie, redirects to `/login`.
- `proxy.ts`: runs in Node (default); negative matcher excluding `_next/static`, `_next/image`, `favicon`, `public` assets; when `webAuthMode()==="required"` and there is no `aw_session` cookie and the path is not `/login`, `/accept-invite`, `/reset-password`, redirect to `/login?next=<path>`. It does no worker call and grants nothing; pages re-check via `requireSession()`.

- [ ] **Step 1: Failing action tests.** Wrong password -> `error` with a generic message and no cookie; 429 -> error with `retryAfterSeconds`; worker down -> "sign-in is unavailable, try again" (distinct text); success sets an HttpOnly cookie with the worker's expiry and redirects to a safe `next`; hostile `next` redirects to `/`; accept-invite success lands signed in; logout clears the cookie even when the worker answers 403.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement actions, proxy and pages.** Forms use `useActionState`, disable the submit while pending, show field-level labelled errors in an `aria-live` region, and `autocomplete` per Global Constraints. The invite and reset pages read the token from `searchParams` (a Promise) on the server and keep it in a hidden field; a missing token shows an "invite link is incomplete" state. Use the glass-panel tokens so the pages match the workspace. Run the `frontend-design` skill's guidance for the visual pass but keep to existing tokens.
- [ ] **Step 4: Wire `requireSession()` into `app/(workspace)/layout.tsx`** (redirect to `/login?next=` on `null`; `off` mode returns a synthetic platform-admin session without calling the worker). Handle `WorkerUnavailableError` with the existing `app/error.tsx`-style unavailable view.
- [ ] **Step 5: `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`; expect PASS.** Commit `feature: add sign-in, invite acceptance, password reset and sign-out pages`.

### Task 4: Role-aware navigation and guards

**Files:**
- Modify: `components/shell/navigation.tsx` (items gain `roles`; export `navigationFor(role: Role): NavRailItem[]`), `components/shell/app-shell.tsx`, `lib/routes.ts` and `tests/routes.test.ts` (new `ADMIN_PATHS`, `AUTH_PATHS` outside `SECTION_PATHS` so the single-segment assertion holds), `app/(workspace)/{controls,experiments,quality,design-system}/layout.tsx` or page files (call `requireAdmin()`), `app/api/experiments/**`, `app/api/policies/**`, `app/api/assistant/**`, `app/api/insights/**` (admin only; return 403 JSON), `app/api/live/**` (any session)
- Create: `components/shell/enterprise-selector.tsx` (admin only; reads/writes `?enterprise=<uuid|unassigned>`), `lib/enterprise-scope.ts` (`parseEnterpriseScope(raw): string | undefined` validating UUID or `unassigned`)
- Modify: `lib/runs-page-load.ts`, `lib/run-load.ts`, `app/api/live/runs/**` to pass the validated `enterprise` query through to the worker for admins; members' value is ignored (the worker also ignores it)
- Test: `tests/navigation.test.ts`, `tests/enterprise-scope.test.ts`

**Interfaces:**
- Produces: `type Role = "platform_admin" | "enterprise_member"`; `requireAdmin(): Promise<Session>` calls `notFound()` for a member; `requireMember()` redirects an admin to `/admin` where the page is member-only (Settings keys). Admin Home stays dataset-based until PR 4; the selector applies to Runs and Live only and is hidden on pages it does not affect.

- [ ] **Step 1: Failing tests.** `navigationFor("enterprise_member")` has exactly Home, Runs, Live, Compare, Settings; admin has all plus Admin. `parseEnterpriseScope` accepts a UUID and `unassigned`, rejects everything else (SQL-ish strings, uppercase UUID variants normalised or rejected consistently). A member-session request to an admin-only API route returns 403 and performs no worker call.
- [ ] **Step 2: Run; expect FAIL.** Implement; run `pnpm lint`, `typecheck`, `test`, `build`; expect PASS.
- [ ] **Step 3: Commit** `feature: filter the workspace navigation and routes by role`.

### Task 5: Enterprise Settings and SDK key manager

**Files:**
- Modify: `app/(workspace)/settings/page.tsx` (member view: Account, SDK keys; admin keeps the existing project settings and gets a link to Admin), `components/pages/settings/settings-form.tsx` untouched except composition
- Create: `components/pages/settings/key-manager.tsx` (client, small), `lib/key-actions.ts` (`"use server"`: `createKeyAction`, `revokeKeyAction`), `components/ui/confirm-dialog.tsx` only if no accessible primitive exists (prefer `sheet`)
- Test: `tests/key-actions.test.ts`

**Interfaces:**
- Consumes: Task 2 `listOwnKeys/createOwnKey/revokeOwnKey`, Task 4 `requireMember`.
- Produces: `createKeyAction(prev, form): Promise<{status:"created"; name; visiblePrefix; token} | error>`: the token is returned once to the client component for display with a copy button and a "this is the only time" notice; it is never put in a URL or stored. `revokeKeyAction(keyId)` requires a confirm step; a 404 from the worker is shown as "key not found".

- [ ] **Step 1: Failing tests:** a created token is not present in the keys list on the next load (list shows prefix only); revoke of another enterprise's key id surfaces the worker 404 as "not found"; an admin session calling `createKeyAction` is refused (admins manage keys from the dashboard); duplicate name 409 shows a field error; empty list, loading and error states render.
- [ ] **Step 2: Implement; run lint, typecheck, test, build; expect PASS.** Reserve a labelled "SDK download" section stub that says the SDK download arrives with the SDK release only if PR 3 is not stacked yet; otherwise leave nothing. Commit `feature: let enterprise members manage their SDK keys`.

### Task 6: Platform admin dashboard

**Files:**
- Create: `app/admin/layout.tsx` (uses the workspace shell, `requireAdmin()`), `app/admin/page.tsx` (enterprises list: name, slug, status, run count, last recorded, users, active keys; create-enterprise form), `app/admin/enterprises/[enterpriseId]/page.tsx` (status control with confirm; users table with deactivate and password-reset; keys table with revoke; invite form; recent runs via `/v1/live/runs?enterprise=`), `app/admin/audit/page.tsx` (cursor-paged using `before`), `lib/admin-actions.ts` (`"use server"` actions for every mutation), `components/pages/admin/*` (enterprise-table, invite-form with one-time link display, status-control, user-table, key-table, audit-table), `lib/admin-links.ts` (`inviteUrl(origin, token)`, `resetUrl(origin, token)` built from the request `Origin`/`Host` allow-list, never from a client-supplied value)
- Modify: `lib/routes.ts` (`ADMIN_PATHS`), nav item "Admin" (Task 4)
- Test: `tests/admin-actions.test.ts`, `tests/admin-links.test.ts`

**Interfaces:**
- Consumes: Tasks 1-4. Every action begins with `requireAdmin()` and returns `{status: "ok" | "error"; message?: string}`; deactivating yourself surfaces the worker's 409 text. Invite and reset results return `{link: string; expiresAt: string}` shown once with a copy control and the 7-day note.

- [ ] **Step 1: Failing tests:** each action refuses a member session before any worker call; invite link is `<origin>/accept-invite?token=...` and `origin` comes from the configured/trusted host, a spoofed `Host` header is not trusted; suspend then reactivate round-trips the status; the audit page requests `before` from the previous page's `next_cursor`; empty states for zero enterprises, zero users, zero runs; "unassigned" history is shown as such and cannot be edited.
- [ ] **Step 2: Implement** pages as server components with small client islands only for forms and copy buttons. Confirm dialogs for suspend, deactivate, key revoke and password reset. Responsive: tables scroll inside labelled containers, long ids wrap or are copyable.
- [ ] **Step 3: `pnpm lint`, `typecheck`, `test`, `build`; expect PASS.** Commit `feature: add the platform admin dashboard for enterprises, users, keys and audit`.

### Task 7: End-to-end, docs and the real-stack check

**Files:**
- Modify: `apps/web/e2e/fixture-api.ts` and `fixture-control.ts` (add scripted `/v1/auth/*`, `/v1/admin/*`, `/v1/enterprise/*` endpoints with a seeded admin and one enterprise), `apps/web/playwright.config.ts` (existing specs run with `AGENTWATCH_WEB_AUTH=off`; add a second project/webServer on its own ports with `required` for the auth specs), `.github/workflows/ci.yaml` only if the new project needs a step (explain in the PR)
- Create: `apps/web/e2e/auth.spec.ts`, `apps/web/e2e/admin.spec.ts`, `docs/enterprise-accounts.md` (operator runbook: first admin, env vars `AGENTWATCH_WEB_AUTH`, `AGENTWATCH_SERVICE_TOKEN`, invite and reset flow, what a member can and cannot see)
- Modify: `docs/project-checklist.md` (dated entries; unverified items stay open), `.env.example`, the PR 1 ADR cross-link

- [ ] **Step 1: Write the specs.** `auth.spec.ts`: unauthenticated `/` redirects to `/login?next=%2F`; wrong password shows the generic error; invite acceptance signs in and lands on Home with member navigation (no Controls/Admin items); a member opening `/admin` gets not-found; logout clears access; hostile `next` lands on `/`; expired session redirects to login. `admin.spec.ts`: create an enterprise, invite a member, copy the link once, suspend (member then sees the suspended message), reactivate, revoke a key, read the audit log. Viewports 390, 768, 1280 plus 200% zoom for `/login`, Settings and the admin enterprise page, with no page-level horizontal overflow.
- [ ] **Step 2: Run `pnpm build` then `pnpm test:e2e`; expect PASS** (existing specs still pass under `off`).
- [ ] **Step 3: Real-stack check.** Start Postgres, a throwaway database, the worker in `required` mode and `pnpm dev` web with `AGENTWATCH_WEB_AUTH=required`; sign in as the admin created with `make create-admin`, create an enterprise, copy the invite link, accept it in a second browser profile, create a key, confirm the member sees no admin routes and the admin sees both enterprises' runs via the selector. Capture screenshots at the four viewports into `docs/evidence/` only if the repo already keeps UI evidence there; otherwise list them in the PR description.
- [ ] **Step 4: Update docs and checklist; run the full verification baseline** (`pnpm lint`, `typecheck`, `test`, `build`, e2e; worker `pytest` and `ruff`; `docker compose config`). Commit `docs: document enterprise sign-in and the admin dashboard` and keep the PR description draft in `.superpowers/sdd/.../pr2-description.md`.

## Self-review

- Spec coverage: sign-in/accept-invite pages (T3), role-filtered nav and enterprise selector (T4), Settings with keys (T5), admin enterprises/users/invites/keys/audit (T6), password-recovery follow-up from PR 1 (T1 and T3), origin check via Server Actions (Architecture, T3/T5/T6), cookie rules (Global Constraints, T2/T3). The SDK download button and the enterprise Home are PR 3 and PR 4 and are not built here.
- Not covered by design: per-source login rate limiting (needs the web server forwarding the client address as a trusted principal); recorded as a follow-up in the PR.
