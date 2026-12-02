# Enterprise accounts: operator runbook

This page is for the person who runs AgentWatch for enterprises: creating the first admin,
configuring web sign-in, inviting people, resetting passwords, and knowing what a signed-in
member can and cannot see. The design is in the
[enterprise accounts spec](superpowers/specs/2026-12-02-enterprise-accounts-design.md), the
decision and its known gaps in [ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md), the
worker's HTTP behaviour in the [ingestion API](ingestion-api.md#authentication-and-tenancy), and
the status of each item in the [project checklist](project-checklist.md#enterprise-identity-and-tenant-isolation-in-the-worker--2026-12-02).

Status (2026-12-02): the worker side (PR 1) and the web sign-in and admin dashboard (PR 2) are
implemented on branches that are not merged. The Python SDK `api_key` argument, the SDK
download and the enterprise Home are later PRs, so no in-repo client other than the web app
presents a credential yet.

## What runs where

The worker owns identity, sessions, SDK keys, the audit log and tenant filtering, all in the
same PostgreSQL database as the runs. The web app is a client of it. After sign-in the web
server keeps the worker's session token in an `HttpOnly`, `SameSite=Lax` cookie named
`aw_session` (`Secure` in a production build) and sends it to the worker as the bearer on every
call. Browser JavaScript never sees the token. The web server's proxy only checks that the
cookie exists; every page, route handler and Server Action asks the worker who the session
belongs to, so a forged or expired cookie never grants access.

## Settings

| Variable | Read by | Meaning |
|---|---|---|
| `DATABASE_URL` | worker, `make create-admin` | PostgreSQL DSN. |
| `AGENTWATCH_AUTH_MODE` | worker | `required` (default): every request needs a bearer. `open` is for local development only and the worker refuses to start in it once any enterprise exists. Leave it unset. |
| `AGENTWATCH_SERVICE_TOKEN` | worker; web server only with `AGENTWATCH_WEB_AUTH=off` | Optional platform service secret (at least 16 characters, use 32 random bytes; guesses are not rate limited). A production web build ignores it. |
| `AGENTWATCH_API_URL` | web server | Worker base URL, for example `http://127.0.0.1:8090`. Must not contain a username or password (it fails closed and logs once). |
| `AGENTWATCH_WEB_AUTH` | web server | `required` (default) or `off` (lowercase; any other value stops the server). `off` makes every visitor a platform admin and is for local development only: `make dev-web` sets it. A production build in `off` mode logs a warning and sends no credential. |
| `AGENTWATCH_WEB_PUBLIC_URL` | web server | The public origin of the web app, scheme and host only, for example `https://agentwatch.example.com`. Invite and reset links are built from it. Required in production: without it the dashboard refuses to create an invite or reset link rather than trust the request's `Host` header. Development and `off` mode fall back to the request's host. Not a secret. |
| `AGENTWATCH_ADMIN_PASSWORD` | `make create-admin` only | The first admin's password, read from the shell environment (the Makefile does not load `.env`). Unset it to be prompted. Never commit a value. |

`.env.example` documents each with a placeholder. The web server reads the root `.env` through
`apps/web/next.config.ts`; a value already in the shell wins.

## First platform admin

No account exists by default. With the worker's database reachable:

```bash
AGENTWATCH_ADMIN_PASSWORD='<a long random password>' make create-admin EMAIL=you@example.com
```

The command migrates the schema, creates one `platform_admin` and never prints the password. It
fails with "A user with that email already exists" if you run it twice. There is no operator
command yet to reset the last admin's password when no admin session is left; keep a second
admin or a database backup (ADR 0016, gap 10).

Start the worker with the default `required` mode and the web app with `AGENTWATCH_WEB_AUTH`
unset (or `required`):

```bash
uv run --package agentwatch-worker uvicorn agentwatch_worker.app:app --port 8090

export AGENTWATCH_API_URL=http://127.0.0.1:8090
export AGENTWATCH_WEB_PUBLIC_URL=http://127.0.0.1:3000
pnpm --filter @agentwatch/web build
pnpm --filter @agentwatch/web start
```

Open the web app and sign in at `/login`. An admin lands on `/admin`.

## Creating an enterprise and inviting people

1. `/admin` > Create an enterprise: a name (up to 80 characters) and a slug (lowercase letters,
   digits and hyphens, 2 to 39 characters, starting with a letter or digit).
2. Open the enterprise, then Invite a member: enter the invitee's email and choose Create invite.
   The page shows the invite link **once**. AgentWatch sends no email; copy the link and send it
   over a channel you trust. The worker stores only a hash of the token, so after you dismiss
   the notice or reload there is no way to show it again: create a new invite instead.
   A link is valid for 7 days and works once. Anyone holding it can create the account for that
   email until it expires, and invites cannot be listed or revoked yet (ADR 0016, gap 13).
3. The invitee opens the link, chooses a password of at least 12 characters, and is signed in on
   Home. The enterprise page then lists them under Users.
4. A member creates SDK keys under Settings > SDK keys. A key is shown once, to the member who
   creates it; admins see only each key's visible prefix. The SDK cannot send a key until the
   SDK PR lands, but the worker accepts them (`Authorization: Bearer aw_live_...`) on the live
   routes.

## Suspending, deactivating and revoking

- **Suspend an enterprise** (enterprise page > Status): every member session and SDK key of that
  enterprise is refused on the next request, recorded runs are kept. A signed-in member's next
  page load goes to `/login?reason=suspended`, which says the account or enterprise is
  suspended; signing in again shows the generic "email or password is incorrect" message, because
  the worker does not reveal why. Reactivate with one click; members sign in again.
- **Deactivate a user** (Users table): revokes that user's sessions. It does not revoke the SDK
  keys they created (ADR 0016, gap 14); revoke those yourself.
- **Revoke a key** (enterprise page > SDK keys, or the member's own Settings): the worker refuses
  it on its next use. Revocation is permanent; the key stays listed as revoked.
- Every one of these is a confirm step in the UI, and each writes an audit event.

## Password reset

There is no self-service recovery and no email. A platform admin opens the enterprise page,
chooses Reset password on the user, confirms, and copies the link shown once (same handling as
an invite; valid 7 days, single use, a newer reset supersedes an unused older one). The user
opens `/reset-password?token=...`, chooses a new password, and is signed in. Resetting revokes
all of that user's other sessions. A reset does not clear a sign-in lockout (10 failures per
15 minutes per email, ADR 0016, gaps 8 and 11), but the reset's own session does not consult it.
An admin can reset another admin.

## Audit log

`/admin/audit` lists events newest first (`login.succeeded`, `login.failed`, `enterprise.created`,
`enterprise.status_changed`, `invite.created`, `invite.accepted`, `user.status_changed`,
`password.reset_requested`, `password.reset`, `key.created`, `key.revoked`) with the actor's
email, target and detail. Tokens and passwords are never recorded, and the page hides
secret-looking detail values as a second line of defence. Failed sign-ins also land here and are
unbounded (ADR 0016, gap 12).

## Behind a reverse proxy or CDN

Server Actions (sign-in, sign-out, the admin and key forms) are protected by Next.js comparing
the request's `Origin` header with its `Host` (or `X-Forwarded-Host`). If your proxy forwards
the public host in `X-Forwarded-Host`, nothing is needed. If it forwards its own internal host
instead, the browser's `Origin` and the server's host differ and **every form is refused until
you list the public host** in `apps/web/next.config.ts`:

```ts
experimental: {
  serverActions: { allowedOrigins: ["agentwatch.example.com"] },
},
```

Write each entry as the host the browser shows, including a port when it is not the default
(`agentwatch.example.com:8443`); `*.example.com` matches one subdomain label. The setting is not
read from an environment variable and is not set in this repository, so a proxied deployment
must add it. Failure is closed: the forms refuse rather than skip the check. Serve the app over
HTTPS in production: the session cookie is `Secure` in a production build, and browsers accept it
over plain HTTP only for `localhost` and `127.0.0.1`. When running more than one web instance,
set the same `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY` on each so action references decrypt everywhere.

Set `AGENTWATCH_WEB_PUBLIC_URL` to that same public origin so invite links point at it.

## What a member can and cannot see

A member belongs to one enterprise and sees only that enterprise's live runs; a run of another
enterprise is a 404, exactly like an unknown id, and a forged `?enterprise=` is ignored.

| | Member | Platform admin |
|---|---|---|
| Home | A static page naming the enterprise (a summary of their runs is the later enterprise Home PR) | The project overview |
| Runs, run page, Live | Their enterprise's live runs only; no saved history and no local artifact files | All runs; the selector in the top bar on Runs and Live filters to one enterprise or Unassigned |
| Compare | Empty with a stated reason: saved history is project-level research data | Saved runs |
| Settings | Account, SDK keys, Workspace and Display preferences; no API URL, readiness or model | Connection and Insights too, no key manager |
| Experiments, Data quality, Controls, design system, assistant, insights, concurrency policy and GPU diagnostics | Not available: pages answer 404 and API routes 403 | Available |
| `/admin` | 404 | Enterprises, users, invites, resets, keys, audit log |

## Known limits

Carried from ADR 0016 and the checklist; read them before exposing the app to an enterprise.

- Counts are not fully hidden: global `sequence` values let one enterprise infer the others'
  aggregate volume until opaque per-scope cursors exist (gap 1).
- A suspended enterprise's members cannot call sign-out; the web app still clears their cookie,
  but the worker session lives until it is reactivated or expires (gap 3).
- The sign-in lockout can be used to block any account, including every admin, and there is no
  per-source rate limit or unlock command (gap 11).
- Invites cannot be listed or revoked and last 7 days (gap 13); SDK keys outlive their creator
  (gap 14); platform principals can read and ingest into any enterprise (gap 5).
- Sessions end after 12 hours idle or 7 days. A page that has been open longer notices on its
  next navigation or refresh.
- Admin pages show the first 10 recent runs of an enterprise and say so; the run page is not
  filtered by `?enterprise=` (a run is read by its id); the enterprise list is read twice per
  admin page load.
- A member's run page shows the concurrency policy panel as unavailable (its route is
  admin-only); a member-aware panel is planned for the enterprise Home PR.
- The browser checks use a scripted worker; the real worker was exercised by hand once (see the
  checklist for the date and what was covered). No load or latency measurement of sign-in or of
  the per-request session lookup exists.
