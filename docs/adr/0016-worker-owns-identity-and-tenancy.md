# 0016: The worker owns identity and tenant isolation

Date: December 2, 2026. Status: proposed in the `feature/enterprise-identity-worker` PR. The
design is in [enterprise accounts](../superpowers/specs/2026-12-02-enterprise-accounts-design.md);
the HTTP behaviour is in [ingestion API](../ingestion-api.md#authentication-and-tenancy).

AgentWatch was a single-operator tool: the worker API and the web app had no sign-in, and no run
had an owner. Enterprises are to record runs from their own clusters and see only their own
evidence, and the operator needs to create, suspend and audit them. The product sells correctly
attributed evidence, so one enterprise reading, counting or inferring another's runs would defeat
its purpose. The question was where identity and tenant filtering live.

**Approaches.**

| | Where identity and tenancy live | Trade-off |
|---|---|---|
| A (chosen) | The worker, in the same PostgreSQL database as the runs | Isolation sits in the store that holds the evidence and covers every client (web, SDK, agent CLI, attribution, future ML). One migration chain. |
| B | Next.js with an auth library; the worker trusts a shared secret and a tenant header | Less sign-in code, but two sources of truth, and isolation depends on every web route sending the right header. SDK keys still need a worker-side check, so the worker would grow tenancy anyway. |
| C | The Go control plane | It is a small stub and Compose does not run the worker. A third service to operate for no gain. |

**Decision.** The worker owns identity and tenancy.

- Migration `0007_enterprise_identity.sql` adds `enterprises`, `users`, `invites`, `sessions`,
  `api_keys` and `audit_events`, and a nullable `enterprise_id` on `live_runs` and `runs`. Existing
  rows keep `NULL` ("unassigned"); no history is rewritten or deleted.
- `live_runs.request_id` is unique per `(enterprise_id, request_id)`, and live record and change
  ids are unique per run (`(run_id, record_id)`, `(run_id, change_id)`). Otherwise a retried
  registration or journal replay by one enterprise would resolve to, or conflict with, another's.
- Four principals are resolved on every request from `Authorization: Bearer`: enterprise member
  (session), SDK key, platform admin (session) and platform service (`AGENTWATCH_SERVICE_TOKEN`).
  Store queries take a `Scope` and filter in SQL, so a route that forgets a filter cannot widen
  access; a run outside the scope is `404`. A route-inventory test fails when a new route is not
  classified as public, sign-in or guarded.
- Passwords use argon2id (`argon2-cffi`); sessions, invite tokens and SDK keys are random, shown
  once and stored as hashes. Sign-in is rate limited and the hashing work is bounded.
- `AGENTWATCH_AUTH_MODE` is `required` by default. `open` keeps an absent header meaning the
  platform service, for local development; `make dev-worker` sets it for its own command only.
  The auth settings are parsed before migrating, so a malformed value stops startup before
  `0007` runs. Open mode logs a warning at every startup and refuses to start when the
  `enterprises` table has any row, unless `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES=1`, which logs a
  second warning.
- A run's policy view (`GET /v1/live/runs/{id}/policy`) shows members and SDK keys what was
  configured and when, with the platform operator's `operator`, `reason` and `request_id` set to
  `null`; platform principals see them.
- The first platform admin comes from `make create-admin` (`identity_cli`); there is no default
  account.

**Consequences.** Isolation is enforced next to the data and tested per route; SSO later is
another way to obtain a session mapped onto the same `users` table, so the tenancy code does not
change. The costs are security-sensitive code in Python (hashing, sessions, rate limiting, audit)
that the operator now owns, and no SSO, MFA or self-service password recovery (gap 10). This change covers the worker; the web sign-in and admin pages follow in PR 2 (below). The
enterprise Home and run assignment to an enterprise are later PRs. The Python SDK `api_key`
argument, `AGENTWATCH_API_KEY` and the `model` label arrived in the SDK PR (PR 3), which also
makes the agent runner and CLI, through `LiveClient`, and the attribution-latency measurement
send a credential; the run publisher (`agentwatch_worker.publish`) and the dataset extractor's
API source (`agentwatch_data.extract`, used by the pipeline DAG when `AGENTWATCH_DATASET_API_URL`
is set) still send none.

## Web layer (PR 2)

The web sign-in and admin pages are a client of this decision and add no second source of
truth. The web server keeps the worker's session token in an `HttpOnly` cookie and sends it as
the bearer on every worker call; the Next.js proxy only checks that the cookie exists, and every
page, route handler and Server Action re-checks the session with the worker and its role, so a
missing check in one route cannot grant access that the worker would refuse. Invite and reset
links are built from `AGENTWATCH_WEB_PUBLIC_URL`, never the request's `Host`. Enterprise members
get only the live API (no saved research history or local artifact files). Server Actions rely on
Next.js's `Origin` and `Host` comparison, so a deployment behind a proxy that does not forward
the public host must list it in `serverActions.allowedOrigins`. Operator steps, what a member
sees and the web-specific limits are in [enterprise accounts](../enterprise-accounts.md).

## SDK distribution (PR 3)

The Python SDK reaches enterprises as one wheel, not through a package index. The wheel is built
at release time with `make sdk-wheel` (`scripts/build_sdk_wheel.py`), which writes the wheel and a
`manifest.json` (file name, version, SHA-256, size, Python requirement, commit) to a directory
the operator mounts and points the web server at with `AGENTWATCH_SDK_DIR`. The web server
re-reads the manifest and wheel on every request and re-checks the file's size and SHA-256
against the manifest before serving those same bytes; any mismatch is a `503` with no wheel. That
check catches a stale, truncated or damaged file. It is not a signature: whoever can write the
directory can write both files. Downloads are not audited because the worker's audit log has no
such action, and the symlink guard on the served file relies on `O_NOFOLLOW` (POSIX only). The
SHA-256 is reproducible only for the same toolchain, and was checked on one machine.

## Known gaps and limits

These are stated so reviewers and operators do not assume more isolation than exists.

1. **Counts are not fully hidden.** `live_runs.sequence` and record `sequence` values come from
   global sequences, and pages and cursors expose them. An enterprise can therefore infer the
   other enterprises' aggregate registration and telemetry volume from the gaps in its own
   values. The spec's anti-goal that no enterprise can "count or infer" others is not fully met.
   Follow-up: opaque per-scope cursors (an API and web cursor contract change, out of scope
   here). Run contents, ids and idempotency keys are not exposed.
2. **Learned-model readings.** The spec limited learned-model evidence to the platform admin.
   This implementation lets a member or SDK key read the per-run learned-model reading and
   `model` status object inside the attribution pages of its own enterprise's runs. The model
   status route (`/v1/live/attribution/model`) and any promotion or audit route stay
   platform-only.
3. **Suspension and logout.** A member of a suspended enterprise is refused `403` on every
   route, including `POST /v1/auth/logout`, so it cannot revoke its own session. The session
   works again when the enterprise is reactivated, until its normal expiry.
4. **Limits are per process.** The hashing concurrency limiter (4 slots) lives in each uvicorn
   process, so `workers` multiplies the number of simultaneous argon2 operations; the 2-second
   wait that returns `429` is likewise per process. Login serialization is a PostgreSQL advisory
   lock per email (3-second wait), shared by all processes, but the connection stays open through
   one argon2 verification, so each process can hold up to 4 such connections.
5. **Platform principals cross tenants.** A platform admin or the platform service may ingest
   into, change and read any enterprise's run. Platform-posted runs belong to no enterprise.
6. **The audit log is append-only by convention.** Application code only inserts; there is no
   trigger or revoked privilege preventing an `UPDATE` or `DELETE` by a database role.
7. **Public and pre-authentication surface.** `/docs`, `/redoc` and `/openapi.json` stay public.
   Malformed JSON can receive `422` before the credential is checked, and the body-size and
   timeout middleware (`400`, `408`, `413`) runs before authentication, so unauthenticated
   callers can reach it.
8. **Poisoned sign-in after an invite.** A caller who sent 10 failed sign-ins for an invitee's
   email before the invite was accepted leaves that email rate limited. Accepting the invite
   still returns a session, but the new user cannot sign in again until the 15-minute failure
   window passes.
9. **Some clients still send no credential.** The Python SDK (and the agent runner and CLI
   built on it) and the attribution-latency measurement send `AGENTWATCH_API_KEY` as the bearer
   since PR 3, and the web server sends the session. Two clients
   send nothing and receive `401` from a `required` worker: the run publisher
   (`agentwatch_worker.publish`, `POST /v1/runs`) and the dataset extractor's API source
   (`agentwatch_data.extract.get_json`, `GET /v1/runs`, used by `python -m agentwatch_data.build --source
   api:...` and by the pipeline DAG when `AGENTWATCH_DATASET_API_URL` is set); dataset builds from
   local run directories are unaffected. Both routes are platform-only, so a fix would send the
   service token. The extractor was not changed here because its source text is part of the
   replay label fingerprint (`labels-v2+d803a9c6`, pinned in the evaluation contracts and
   `test_replay_labels.py`), so editing it needs a coordinated label-version decision. The Go CLI
   (`apps/cli`) only prints its version and never calls the worker. The SDK sends the key over plain `http://` if given one; nothing in the
   client enforces `https`.
10. **Password recovery is an admin-issued reset only.** A platform admin can issue a single-use
    reset token for any active user, including another platform admin
    (`POST /v1/admin/users/{user_id}/password-reset`); the user sets a new password at
    `POST /v1/auth/reset-password`, which revokes all of that user's sessions and returns a new
    one. Migration `0008` stores the token as an `invites` row with `purpose='password_reset'`
    (7-day lifetime, hash only, single use; a newer token supersedes an unused older one), and
    `accept-invite` and `reset-password` each refuse the other's token. The token is delivered by
    the admin out of band, like an invite link. The sign-in lockout is counted from append-only
    audit rows, so a reset does not clear it; the reset's own session does not consult it.
    Deactivating a user, and suspending an enterprise, expire the pending reset links (and, for a
    suspension, the unused invites) so reactivation does not revive them. An admin can reset any
    user, including another admin, and then sign in as them with the link they issued: the
    `password.reset` audit event records the target user as actor, so the log cannot show who
    redeemed the link (`password.reset_requested` names the issuing admin). Issuing a token
    leaves the user's sessions and password working until it is used; since 2026-12-02 an admin
    can end every session at once with `POST /v1/admin/users/{user_id}/sessions/revoke`
    (`user.sessions_revoked`), which leaves the password and pending token unchanged. A
    signed-in user (member or admin) changes their own password with
    `POST /v1/auth/change-password`: the current password is verified under the same per-email
    advisory lock and failure count as `login` (a wrong one is a `login.failed` row with detail
    `via: change_password`, so it shares the lockout), and on success the hash is replaced, the
    caller's session is kept, every other session of the user is revoked, the user's pending
    reset token is expired (since 2026-12-05, so a token issued before the change cannot replace
    the new password) and `password.changed` is recorded, in one transaction; a new password
    equal to the current one is refused. Still missing: an operator CLI to reset the last platform
    admin when no admin session is left.
11. **The sign-in lockout can be used against any account.** 10 failed sign-ins for one email
    within 15 minutes rate limit that email, and failures are counted for unknown emails too.
    Anyone who can reach the worker can sustain the lockout indefinitely, including for every
    platform admin. This blocks new sign-ins, so `/v1/admin/*` administration (which needs an
    admin session) is blocked once existing admin sessions expire (12 hours idle, 7 days
    absolute); admins with a live session keep access meanwhile.
    Follow-up: per-source limiting (the web server forwards the client address as a trusted
    service principal) and/or an operator-side unlock command. The limiter is unchanged here.
12. **Failed sign-ins flood the audit log.** Sign-in needs no credential, every failed sign-in
    appends a `login.failed` row to `audit_events`, and each distinct typed value gets its own 10
    recorded failures before it is rate limited. Anyone who can reach the worker can therefore grow `audit_events` without bound
    and push admin events off the first pages of `GET /v1/admin/audit`. A typed value that is
    not a valid email is stored only as `hash:` plus 16 hex characters of its SHA-256, so the
    log does not hold a password typed into the email field unless that password itself passes
    the email check (exactly one `@`, no spaces, at most 254 characters). Follow-up: a separate, prunable
    `login_attempts` table for the failure count, leaving `audit_events` to account changes.
13. **Invites cannot be listed or revoked.** An unaccepted invite stays usable until it expires
    7 days after creation, including a `platform_admin` invite, and there is no route to list
    or cancel one; a leaked invite token is valid for that whole time. Follow-up before the
    admin dashboard PR: list and revoke routes, and a shorter lifetime for admin invites.
14. **SDK keys outlive their creator by default in the API.** Keys belong to the enterprise
    (`api_keys.enterprise_id`); `created_by` is their only link to a user. Since 2026-12-02,
    `PATCH /v1/admin/users/{user_id}` with `revoke_keys: true` (allowed only with
    `status: deactivated`) revokes, in the deactivation's transaction, every active key whose
    `created_by` is that user, writing one `key.revoked` event per key (detail
    `reason: creator_deactivated`). The field defaults to `false` so existing clients keep their
    behaviour; the admin dashboard sends `true` only when the admin ticks its Deactivate
    dialog's key option ("Also revoke the N SDK keys they created", unticked by default since
    2026-12-04, because keys may feed production pipelines and reactivation does not restore
    them). A key with a `NULL` creator, or one created by another member, is never revoked this
    way, and reactivating the user does not restore revoked keys.
15. **Service token strength.** `AGENTWATCH_SERVICE_TOKEN` needs only 16 characters, and
    attempts to guess it are not rate limited or counted. Use at least 32 random bytes (for
    example `secrets.token_urlsafe(32)`) and keep the worker off untrusted networks.
16. **Per-request cost is unmeasured.** Resolving a credential opens its own PostgreSQL
    connection in addition to the route's, and `resolve_session` writes `last_seen_at` on every
    request. No load or latency measurement was made.
17. **Record ids are unique per run, not per enterprise.** Since `0007` the same record or
    change UUID in two runs of one enterprise is accepted as two separate records; before, it
    was `409`. Within a run the rules are unchanged.
18. **Tenants share global locks and have no quotas.** Live run creation from every enterprise
    serializes on one advisory lock (730502), and coding-agent run creation and policy changes
    also share the policy lock (730503), so one enterprise's registration burst delays every
    other's. There are no per-enterprise quotas on
    runs, records, keys or users.

**Migration 0007, upgrade and recovery.** The migration is transactional and adds tables and
columns, but it also drops the old `UNIQUE(request_id)` on `live_runs` and the global primary keys
of `live_records` and `live_run_changes`. Once two enterprises share a `request_id` or a record
id, those constraints cannot be restored. Rolling the application back is not a safe recovery: the
pre-`0007` worker has no authentication and no tenant scoping, and its registration lookup is
`WHERE request_id = %s` with `fetchone`, so once two enterprises share a `request_id` a retry
resolves to an arbitrary enterprise's run. An application-only rollback is acceptable only on a
private single-operator network before any enterprise data or shared ids exist; otherwise recover
by restoring the backup taken before upgrading. Upgrade in this order:

1. Back up the database (`pg_dump`) and keep the backup until the upgrade is accepted.
2. Deploy the new worker. Startup first refuses a malformed `AGENTWATCH_AUTH_MODE` or
   `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES`, or an `AGENTWATCH_SERVICE_TOKEN` shorter than 16
   characters or not valid UTF-8, before touching the schema, then applies `0007` under the
   migration lock. In `open` mode it then refuses to start if any enterprise exists.
3. Run `AGENTWATCH_ADMIN_PASSWORD=<value from your secret store> make create-admin EMAIL=<address>`
   once (or omit the variable to be prompted).
4. Set `AGENTWATCH_SERVICE_TOKEN` on the worker. The agent, CLI and attribution-latency
   measurement present the same value as `AGENTWATCH_API_KEY` (or an enterprise SDK key to
   record into one enterprise); the web server presents it only with `AGENTWATCH_WEB_AUTH=off`.

The web sign-in and SDK-key work exists on unmerged branches. Until it merges and the run
publisher and the dataset extractor's API source can send a credential (they still cannot), a
shared deployment must stay on the pre-upgrade worker: do not upgrade a shared worker until its
clients can send credentials. `open` mode makes
every caller without a header the platform service, which reads every enterprise's runs, so it
is only for a single-operator worker on a private network with no enterprise data; the worker
enforces the last part by refusing open mode beside enterprise accounts unless
`AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES=1` is set.
`make dev-worker` runs in `AGENTWATCH_AUTH_MODE=open` for local development only; any shared or
production deployment must leave the default `required`.
