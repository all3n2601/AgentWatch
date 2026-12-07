# Persistent runs and ingestion

For incremental lifecycle events before completion, see [live ingestion](live-ingestion.md).
Its UUID-specific API is additive; the completed-run endpoints below retain their behavior.

Start Docker, run `make infra-up`, then run `make dev-worker` in a terminal. Start the dashboard
with `make dev-web` in another terminal. The API binds to localhost on port 8090, with generated
OpenAPI documentation at `http://127.0.0.1:8090/docs`.

The default development database is `agentwatch` on localhost:5432. Export `DATABASE_URL` to
override the API connection, or configure Compose's `POSTGRES_DB`, `POSTGRES_USER`, and
`POSTGRES_PASSWORD` consistently. Values in `.env.example` are development defaults.

## Record and import

- `make import-runs`: save the two existing local experiments without rerunning their workloads.
- `make record-coding`: run the coding test tool and publish results, spans, and samples.
- `make record-cpu`: run the CPU workload and publish it.
- `make demo-coding` / `make demo-cpu`: continue to generate local artifacts without publishing.

An inconclusive experiment can still be published so its failed checks remain visible. Local
evidence remains on disk if publishing fails. Retry using the publisher instead of rerunning:

```sh
uv run --package agentwatch-worker python -m agentwatch_worker.publish --output .data/coding-demo --kind coding
```

Configure `AGENTWATCH_API_URL` for both the web server and publisher when the API uses another
address. The browser calls same-origin dashboard endpoints, so it does not need cross-origin access.

## HTTP contract

| Endpoint | Purpose |
|---|---|
| `POST /v1/runs` | Ingest `{kind, result, spans, samples}` atomically |
| `GET /v1/runs?limit=50&before=<cursor>` | List completed runs, newest first, with stable cursor pagination |
| `GET /v1/runs/<uuid>` | Read saved run results and metadata |
| `POST /v1/runs/<uuid>/telemetry` | Append a validated `{spans, samples}` batch for known steps |
| `GET /v1/runs/<uuid>/artifacts/results.json` | Download the saved result |
| `GET /v1/runs/<uuid>/artifacts/spans.jsonl` | Download saved OpenTelemetry spans |
| `GET /v1/runs/<uuid>/artifacts/samples.jsonl` | Download saved CPU samples |
| `GET /readyz` | Check database readiness |
| `GET /healthz` | Check the API process |

The result contract mirrors the current demo's `results.json`: UUID run ID, experiment settings,
unique completed steps, baseline measurements, evaluation results, checks, and limitations.
It validates timing order, duration breakdown, queue fractions, baseline repeat count, and
agreement between overall acceptance and individual checks. Nonfinite numeric evidence is rejected.

Spans use the OpenTelemetry SDK's JSON export shape: name, hexadecimal trace/span context,
timezone-aware start/end, attributes, and optional additional SDK fields. Run and step attributes
must refer to the saved experiment. This JSON endpoint is not an OTLP receiver. Samples retain
Linux pressure/cgroup measurements or explicit unavailable values with nanosecond timestamps.

New runs return 201. Repeated identical imports return 200 and counts of newly added telemetry.
Conflicting identities return 409, invalid contracts return 422, and missing runs return 404.
A `POST` body over 16 MiB (`LEGACY_MAX_BODY_BYTES`, about twice the largest contract-valid run)
returns 413, and a body not received within 10 seconds returns 408 (`400` for an invalid
`Content-Length`). These bounds run before authentication, so an unauthenticated caller can
receive them. A declared `Content-Length` over the cap is refused before the body is requested;
a chunked body without one is read only until it exceeds the cap, so at most the cap plus one
chunk is held in memory. Every response in this document except those of `/healthz`, `/readyz`
and the documentation routes assumes a credential; see the next section.
Database failures return 503 without exposing connection details. Empty optional telemetry batches
are permitted; list requests accept 1–100 runs. The dashboard initially loads 100 and offers
older-page loading when a cursor is available. The live run list can also be searched and
filtered by state across the whole history ([below](#searching-the-live-run-list)).

## Authentication and tenancy

The worker resolves every request to one principal from an `Authorization: Bearer <token>`
header. `AGENTWATCH_AUTH_MODE` selects what an absent header means:

| Mode | Absent `Authorization` header | Use |
|---|---|---|
| `required` (default) | `401` | Any shared or production deployment |
| `open` | The platform service principal | Local development only, on a database with no enterprise accounts; `make dev-worker` sets it for that command alone |

A malformed value of `AGENTWATCH_AUTH_MODE` or `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES`, or an
`AGENTWATCH_SERVICE_TOKEN` shorter than 16 or longer than 512 characters, or not valid UTF-8,
stops the worker at startup before any migration runs. Use at least 32 random bytes for the service token; attempts
to guess it are not rate limited. In `open` mode the worker logs a warning at every startup and,
after migrating, refuses to start (`RuntimeError`) when the `enterprises` table has any row,
because every caller without a header could then read and change those enterprises' runs. To
accept that exposure on a private single-operator network, set
`AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES=1`; the worker then starts and logs a second warning.
`required` mode is unaffected. A presented token is always checked, even in `open`
mode: an unknown, revoked or expired token is `401` there too. Tokens are random, opaque and
stored only as hashes. Passwords use argon2id (12 to 256 characters). A credential is never
echoed in a response or a log.

| Principal | Credential | Resolved from |
|---|---|---|
| Enterprise member | `aw_sess_...` session token from `POST /v1/auth/login` or `accept-invite` | `sessions`, 7 days absolute and 12 hours idle |
| SDK key | `aw_live_...` key from `POST /v1/enterprise/keys` | `api_keys`, until revoked |
| Platform admin | `aw_sess_...` session of a user with role `platform_admin` | `sessions` |
| Platform service | `AGENTWATCH_SERVICE_TOKEN` (or no header in `open` mode) | The environment; its runs belong to no enterprise |

The Python SDK's `LiveClient` sends a bearer from its `api_key` argument, else
`AGENTWATCH_API_KEY`, and sends no header when neither is set. Give a producer an SDK key to
record into one enterprise; give it the platform service token to record unassigned runs (the
agent runner and CLI read the same variable). The run publisher behind `make record-*` and
`make import-runs` (`agentwatch_worker.publish`) and the dataset extractor's API source send no
credential and get `401` from a `required` worker. A `401` or `403` raises
`AgentWatchAuthError` naming the variable, never the key. See the
[SDK README](../packages/sdk-python/README.md).

| Route | Member | SDK key | Platform admin | Platform service |
|---|---|---|---|---|
| `GET /healthz`, `GET /readyz`, `/docs`, `/redoc`, `/openapi.json` | public | public | public | public |
| `POST /v1/auth/login`, `POST /v1/auth/accept-invite`, `POST /v1/auth/reset-password` | public | public | public | public |
| `POST /v1/auth/logout`, `GET /v1/auth/me`, `POST /v1/auth/change-password` | yes | no | yes | no |
| `/v1/admin/*` (enterprises, enterprise key list, users, sign a user out everywhere, password reset, invites, key revoke, audit) | no | no | yes | no |
| `/v1/enterprise/keys*` (list, create, revoke own keys) | yes | no | no | no |
| `GET /v1/live/whoami` (the identity the worker resolved for the credential: kind, enterprise, and for an SDK key its id, name and visible prefix; never the token) | yes, with its enterprise | yes, with its enterprise and key | yes, no enterprise | yes, no enterprise (also in open mode without a credential) |
| `/v1/live/runs*` create, list, state counts (`GET /v1/live/runs/counts`), read, records, state, run policy link, attributions | own enterprise | own enterprise | all, or filtered with `?enterprise=` | all, or filtered |
| `GET /v1/live/analysis/slow-runs`, `GET /v1/live/analysis/paths` (run analyses, [live ingestion](live-ingestion.md#run-analyses)) | own enterprise | own enterprise | all, or filtered with `?enterprise=` | all, or filtered |
| `GET /v1/policies/concurrency/{target}` (the active version) | no | yes, with `operator`, `reason` and `request_id` null | yes | yes |
| `/v1/policies/concurrency/{target}/versions` (history and changes), `GET /v1/live/attribution/model`, `POST /v1/live/drift` (drift bin counts) | no | no | yes | yes |
| `/v1/runs*` (legacy import, history, telemetry, artifacts) | no | no | yes | yes |
| `GET /v1/admin/analysis/customer-health`, `GET /v1/admin/analysis/server-load` (read-only analyses, described below) | no | no | yes | no |

`?enterprise=` accepts an enterprise UUID or `unassigned` and is honoured only for platform
principals; members and keys are pinned to their own enterprise and the value is ignored.
Runs recorded before accounts existed, and runs posted by a platform principal, have no
enterprise ("unassigned") and are visible only to platform principals.

### Searching the live run list

`GET /v1/live/runs` filters in PostgreSQL over every run in the caller's scope (above), so a
search covers the whole history, not one page:

| Parameter | Meaning |
|---|---|
| `q` | Up to 200 characters (`MAX_RUN_SEARCH_LENGTH`); surrounding whitespace is ignored and a blank value means no search. Matches a run id by prefix of its lowercase canonical form (a full id is its own prefix), or the registered `task_id` or `model` label by case-insensitive substring. `%`, `_` and `\` match themselves. Control characters (including NUL) return `422` |
| `state` | Repeat to keep any of `queued`, `running`, `completed`, `failed`, `cancelled` (at most five values; others return `422`) |
| `include_counts` | `true` adds `counts: {total, matched}`: every run in the scope, and the runs matching `q` and `state` across all pages. Without it `counts` is `null` |

Paging keeps the existing cursor: pass the previous page's `next_cursor` as `before` with the
same filters. `sequence` never changes, so a filtered walk neither repeats nor skips a run,
except one whose state changes between pages (each page lists runs by their state when it is
read). With counts, the page and its counts are read in one `REPEATABLE READ` snapshot. Every
value is a bound parameter. The Python SDK's `LiveClient.list_runs(search=, states=,
include_counts=)` sends the same parameters and checks them before sending.

Measured 2026-12-02 on a copy of a review database (5,929 live runs, 1,835,229 live records)
on the development laptop: the list queries scan only `live_runs`, and `EXPLAIN ANALYZE`
gave 1.7 ms for a state filter, 2.8 ms for a search under the `unassigned` scope and 2.8 ms
for the counts, so no index was added. Over HTTP (20 requests each, session credential, worker
on the same machine, no other load) the median was 44 ms for the unfiltered list without
counts, 46-48 ms with counts or a state filter and 41-56 ms with a search (largest single
request 80 ms), so the time is mostly per-request connection and credential work. The scan
grows with the number of runs in a scope; revisit an index (for example a trigram index on the
task id) when a scope holds far more runs.

`GET /v1/live/runs/{UUID}/policy` shows a member or SDK key each linked policy version's target,
version, action, limits, `restored_from`, controlled services, enforcement scope and creation
time, with the platform operator's `operator`, `reason` and `request_id` set to `null`. Platform
principals see those three fields.

Failures: `401` for an absent (in `required` mode), malformed, unknown, revoked or expired
credential, with `WWW-Authenticate: Bearer` and one message for every cause; `403` for an
authenticated principal the route does not allow, or a member or SDK key of a suspended
enterprise (checked on every request, so suspension and revocation take effect on the next call;
deactivating a user revokes that user's sessions, so their tokens then get `401`); `404` for a run outside the caller's enterprise, identical to a run that does not
exist; `429` with `Retry-After` for sign-in. Dependencies run before body validation, so an
unauthenticated well-formed request is `401`, but malformed JSON can receive `422` before the
credential is checked, and the body-size bounds above run first.

A live run's `request_id` is unique per enterprise (unassigned runs form one more scope), so
two enterprises may register the same `request_id` and receive different runs. Records and
changes are keyed by `(run_id, record_id)` and `(run_id, change_id)`, so retried journals
replay in each enterprise without conflict. Run history recorded before migration `0007` is
not rewritten.

Request bodies are capped before parsing: 1 MiB for `/v1/live/` and `/v1/policies/`, 16 KiB for
`/v1/auth/`, `/v1/admin/` and `/v1/enterprise/`, and 16 MiB for legacy `/v1/runs`; each has a
10-second receive timeout (`408`). `login`, `accept-invite` and `reset-password` cost one argon2 operation each:
at most 4 run at once per worker process, a request that cannot get a slot within 2 seconds is
`429`. The first 10 failed sign-ins for one email within 15 minutes return `401`; attempts after
them return `429` until the window passes, whether or not the email exists. A failed sign-in is
audited with the lowercase email as its target when the typed value is a valid email, and
otherwise only as `hash:` plus 16 hex characters of its SHA-256; the failure count uses the
same value. A password typed into the email field is therefore not stored, unless it happens to
pass the email check (exactly one `@`, no spaces, at most 254 characters). Anyone who can reach
the worker can therefore keep an account, including a platform admin, from signing in (admins
with a live session keep access until it expires). The hashing limit is per process and the
lockout is per database; see the known gaps in
[ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md).

Bootstrap, with no default account: run `make create-admin EMAIL=you@example.com` once
(password from `AGENTWATCH_ADMIN_PASSWORD` or a prompt). The admin signs in, creates an
enterprise, and creates an invite; the response carries the invite token once, to be copied
to the invitee (no email is sent). The invitee accepts it with a password, signs in, and creates
SDK keys; a key is shown once at creation.

Password reset is issued by a platform admin: `POST /v1/admin/users/{user_id}/password-reset`
returns `{token, email, expires_at}` once (`201`, `Cache-Control: no-store`; `404` for an
unknown user, `409` for a deactivated user or one of a suspended enterprise). The admin copies
the token to the user (no email is sent), who submits `{token, password}` to the public
`POST /v1/auth/reset-password` (`201` with a session as `login` returns; `400` for an unknown,
expired, used or wrong-purpose token). A reset token lasts 7 days, is stored only as a hash, is
single use, and is superseded by a newer one for the same user; it works only on
`reset-password`, and invite tokens work only on `accept-invite`. Resetting sets the new
argon2id hash, revokes every session of that user and writes `password.reset_requested` and
`password.reset` audit events (never the token or password). A platform admin can be reset by
another admin or by themselves. A lockout from failed sign-ins is counted from append-only audit
rows and is not cleared by a reset, but the reset returns a session directly. There is no
operator command yet to reset the last platform admin when no admin session is left.
`GET /v1/admin/enterprises/{enterprise_id}/keys` lists one enterprise's keys (`visible_prefix`,
never a secret; revoked keys included; `404` for an unknown enterprise).

`PATCH /v1/admin/users/{user_id}` takes `{status, revoke_keys}`; `revoke_keys` (default `false`,
`422` unless `status` is `deactivated`) also revokes, in the same transaction, every active SDK
key whose `created_by` is that user, with one `key.revoked` audit event each (detail `reason:
creator_deactivated`). The response is the user plus `keys_revoked`. Keys created by other
members, and keys with no recorded creator, are untouched.
`POST /v1/admin/users/{user_id}/sessions/revoke` ends every live session of that user at once
and returns the user plus `sessions_revoked` (`404` for an unknown user); the password and any
pending reset token are unchanged, and `user.sessions_revoked` is audited.
`POST /v1/auth/change-password` takes `{current_password, new_password}` (new: 12 to 256
characters) from a member or admin session and returns `{other_sessions_revoked}` (`200`,
`Cache-Control: no-store`). The caller's session stays live, every other session of the user is
revoked and the user's pending reset token is expired, in one transaction; `password.changed`
is audited. A new password equal to the current one is `422` "new password must differ from the
current password" and is not counted. A wrong current password is `400` "Current password
is incorrect" (not `401`, since the session is valid), is recorded as `login.failed` with detail
`via: change_password` and counts toward the sign-in lockout, which answers `429` here as it does
for `login`. The route shares the 4-slot hashing limit.
`POST /v1/enterprise/keys` is `409` when the creating member is deactivated while the request is
in flight (as it is for a suspended enterprise); the creator's row is locked while the key is
created, so a concurrent deactivation with `revoke_keys` either refuses the key or revokes it.

The web sign-in, invite, password-reset and admin pages that call these routes are described in
the [enterprise accounts runbook](enterprise-accounts.md). Not part of the worker change, and not
available yet: the Python SDK `api_key` argument and `model` label, the enterprise Home, and assigning existing runs to
an enterprise. The in-repo clients (`publish`, the agent CLI, the dashboard's server fetches,
the Python SDK) do not send an `Authorization` header yet, so against a worker in `required`
mode they receive `401`; use `make dev-worker` (`open` mode) for local work until those
changes land. The sign-in, admin and enterprise routes are described in
[identity OpenAPI](../api/openapi/identity.json) and the live, policy and attribution routes in
their documents; the legacy `/v1/runs*` routes and the health and documentation routes are in no
published OpenAPI document.

`GET /v1/admin/analysis/customer-health` and `GET /v1/admin/analysis/server-load?days=` (1 to 366,
default 90; `422` outside that) are read-only platform-admin analyses (`403` for members, SDK keys
and the platform service token, `401` without a valid credential). Both read one `REPEATABLE READ
READ ONLY` snapshot under the worker's 5 s statement and 3 s lock timeouts and answer `503` when
that runs out. Customer health returns every enterprise (bounded by the number of enterprises; at
most 5 flagged keys each, with a count of the rest) with its journey dates, people, invites, keys,
run activity and the status the worker's rules decided (`agentwatch_worker/customer_health.py`,
thresholds returned with the answer), plus one row for unassigned runs. Its typical run times
(median over the newest 200 completed runs of each company this week) are the only figures read from
`live_records`, so they are read last, in a savepoint, under a 2 s statement timeout
(`RUN_TIME_STATEMENT_TIMEOUT`): when that runs out the answer is still `200`, with
`run_times_available: false` and every `typical_run_seconds` null; no rule uses run times, so every
status is unchanged. Server load returns counts and payload sizes from the per-minute roll-up
(`live_record_minutes`, see [live
ingestion](live-ingestion.md#per-minute-record-totals-migration-0009)): per day, per day and UTC
hour, the 6 busiest minutes with their top 3 tasks, per enterprise, the typical weight of a finished
run per declared `sampling_interval_seconds` (at most 8 groups; the runs with records in the window,
each weighed with every record it stored), weekly stored payload (at most 52 weeks, earlier weeks
summed) and an estimate that repeats the last 4 complete weeks' pace for 4 weeks. Times are the
server's `received_at` in UTC (the snapshot sets its session time zone to UTC, so windows are whole
UTC days whatever the database's `TimeZone`); nothing in either answer names the person or key that
sent a run. Payload sizes are `pg_column_size` sums, an approximation of disk use.

Recovery: rolling the worker back to a pre-`0007` version removes all authentication and tenant
scoping, and once two enterprises share a `request_id` its registration lookup can return another
enterprise's run. Roll back the application alone only on a private single-operator network
before any enterprise data exists; otherwise restore the backup taken before the upgrade (ADR
0016, upgrade and recovery).

## Dashboard behavior

The run picker selects saved evidence by UUID. Comparisons only offer runs of the same kind and
identify different workload settings. Timing differences describe observations, not proven causal
improvements. Refresh preserves the selected run while bringing in newly recorded history.

If the API is unavailable, the dashboard labels its local-file fallback explicitly. A download
requested for a saved UUID never silently substitutes the newest local file.

## Verification and scope

Run database integration tests against an explicitly selected test connection:

```sh
AGENTWATCH_TEST_DATABASE_URL=postgresql://agentwatch:agentwatch_dev@localhost:5432/agentwatch uv run pytest
```

Each database test creates and removes its own uniquely named schema; it does not clear run history.
CI supplies a dedicated PostgreSQL service and runs these checks automatically.

This API stores completed CPU/coding experiments and live run state. Access is authenticated and
scoped to an enterprise as described above; local development runs the worker in `open` mode, in
which an absent header is the platform service. The current UI still distinguishes observed queue
delays from hardware saturation and does not claim calibrated ML confidence.
