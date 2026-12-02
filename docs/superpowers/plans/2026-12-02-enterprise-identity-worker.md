# Enterprise Identity and Tenancy in the Worker: Implementation Plan (PR 1 of 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The worker authenticates every caller, stores each live run under one enterprise, and refuses cross-enterprise reads and writes; the platform admin can create enterprises, invite users and manage SDK keys through the worker API.

**Architecture:** A new identity layer in `services/worker` (credentials, an `IdentityStore` on the existing `RunStore` connection, principal resolution as FastAPI dependencies) plus a `Scope` value that the run stores apply as an SQL predicate. Web pages, the SDK key header, the `model` label and the Home page are later PRs (see the spec's order of work); this PR changes only the worker, its migrations, its API definitions and docs.

**Tech Stack:** Python 3.13, FastAPI, psycopg 3 (raw SQL, `dict_row`), pytest with the isolated-schema PostgreSQL fixture, `argon2-cffi` (new dependency, password hashing only).

**Spec:** `docs/superpowers/specs/2026-12-02-enterprise-accounts-design.md`

## Global Constraints

- Migration files go in `services/worker/src/agentwatch_worker/migrations/` as `0007_enterprise_identity.sql`; never edit `0001`-`0006`; runs under the existing advisory-lock migrator in `RunStore.migrate`.
- Authentication header: `Authorization: Bearer <token>`. Token prefixes: sessions `aw_sess_`, invites `aw_inv_`, SDK keys `aw_live_`. Tokens are `prefix + secrets.token_urlsafe(32)`; only `sha256` hex of the whole token is stored; SDK keys also store a 12-character visible prefix.
- Roles: `platform_admin` (no enterprise), `enterprise_member` (exactly one enterprise). Principals: `member`, `sdk_key`, `platform_admin`, `platform_service`.
- A run outside the caller's scope returns 404 with the same body as a run that does not exist. Suspended enterprise, deactivated user and revoked key are refused on the next request, including telemetry for runs already registered.
- Constants (named, in `identity_limits.py`): `SESSION_ABSOLUTE_SECONDS = 604800`, `SESSION_IDLE_SECONDS = 43200`, `INVITE_SECONDS = 604800`, `LOGIN_FAILURE_LIMIT = 10`, `LOGIN_FAILURE_WINDOW_SECONDS = 900`, `KEY_USED_UPDATE_SECONDS = 300`, `MIN_PASSWORD_LENGTH = 12`.
- Environment: `AGENTWATCH_AUTH_MODE` is `required` (default) or `open` (unauthenticated callers resolve to `platform_service`; local development only). `AGENTWATCH_SERVICE_TOKEN`, when set, resolves `Bearer <value>` to `platform_service`. `make dev-worker` sets `AGENTWATCH_AUTH_MODE=open` explicitly so the current local flows keep working until PRs 2-3.
- Secrets never appear in logs, error bodies, tests' assertion messages or fixtures; tests generate throwaway passwords at runtime.
- No fabricated or backfilled data: rows recorded before this PR keep `enterprise_id` NULL ("unassigned").
- Python style: Ruff clean, annotations on new code, parameterized SQL only (column names in predicates come from code constants, never request input).

## Review Focus

1. The same `request_id` registered by two enterprises yields two runs, and a replay inside one enterprise stays idempotent (Task 6).
2. Another enterprise's run UUID, via every read and write route, looks exactly like a missing run (Tasks 6, 7).
3. Suspension, deactivation and revocation stop an in-flight run's next telemetry batch without altering stored evidence (Tasks 5, 6).
4. Invite reuse, expiry and email case ("A@x.com" vs "a@x.com") cannot create a second account or reuse a token (Task 3).
5. Login failure is indistinguishable for an unknown email and a wrong password, including timing (Task 4), and no response or log contains a token or password (Task 8).

---

### Task 0: Branch and docs

- [ ] **Step 1:** `git fetch origin`, then create `feature/enterprise-identity-worker` from `origin/main` (not from `feature/agent-journal-import`). Commit only the spec and this plan on it as `docs: design and plan enterprise identity in the worker`, with no attribution trailer (the repository owner opted out).
- [ ] **Step 2:** `uv run pytest services/worker/tests -q` with `AGENTWATCH_TEST_DATABASE_URL` set to a dedicated test database; record the baseline pass count in the PR description.

### Task 1: Migration 0007

**Files:** Create `migrations/0007_enterprise_identity.sql`; Test `services/worker/tests/test_identity_migration.py`.

**Produces:** tables and columns later tasks rely on.

| Table | Columns (types are PostgreSQL) |
|---|---|
| `enterprises` | `enterprise_id uuid pk`, `name text not null`, `slug text unique not null`, `status text check in ('active','suspended') default 'active'`, `created_at timestamptz default now()` |
| `users` | `user_id uuid pk`, `email text not null` with unique index on `lower(email)`, `password_hash text not null`, `role text check in ('platform_admin','enterprise_member')`, `enterprise_id uuid references enterprises`, `status text check in ('active','deactivated')`, `created_at`; check: `(role='platform_admin') = (enterprise_id IS NULL)` |
| `invites` | `token_hash text pk`, `email text not null`, `role`, `enterprise_id` (same check as users), `expires_at`, `accepted_at null`, `created_by uuid references users`, `created_at` |
| `sessions` | `token_hash text pk`, `user_id references users`, `created_at`, `last_seen_at`, `expires_at`, `revoked_at null` |
| `api_keys` | `key_id uuid pk`, `enterprise_id references enterprises not null`, `name text`, `visible_prefix text`, `key_hash text unique`, `created_by references users`, `created_at`, `last_used_at null`, `revoked_at null` |
| `audit_events` | `event_id bigserial pk`, `at timestamptz default now()`, `actor_user_id null`, `enterprise_id null`, `action text`, `target text null`, `detail jsonb default '{}'`; rows are never updated or deleted |

Also: `ALTER TABLE live_runs ADD COLUMN enterprise_id uuid REFERENCES enterprises`; same for `runs`; drop the `live_runs` `request_id` unique constraint (look up its name with `\d live_runs`; it is auto-named) and add `CREATE UNIQUE INDEX live_runs_request_per_enterprise ON live_runs (COALESCE(enterprise_id, '00000000-0000-0000-0000-000000000000'::uuid), request_id)`; add `CREATE INDEX live_runs_enterprise_sequence ON live_runs (enterprise_id, sequence DESC)`.

- [ ] **Step 1: Write failing tests** in `test_identity_migration.py` using the `client` fixture's `app.state.store.connect()`:
  - `test_upgrade_from_0006_keeps_existing_runs`: build a schema by executing migration files `0001`-`0006` by hand, insert one `live_runs` and one `runs` row, execute `0007`; assert both rows survive with `enterprise_id IS NULL`.
  - `test_request_id_unique_per_enterprise`: two enterprises may share a `request_id`; a duplicate inside one enterprise (and a duplicate among NULL-enterprise rows) raises `psycopg.errors.UniqueViolation`.
  - `test_user_role_enterprise_check`: a `platform_admin` with an enterprise, and a member without one, both raise `CheckViolation`; `Alice@x.com` then `alice@x.com` raises `UniqueViolation`.
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_identity_migration.py -v`; expect FAIL (no `enterprises` table).
- [ ] **Step 3:** Write the SQL above. Single transaction, additive only.
- [ ] **Step 4:** Run the same command; expect PASS. Then run `uv run pytest services/worker/tests/test_live_api.py -q`; expect PASS (the old constraint is gone but behaviour is unchanged until Task 6).
- [ ] **Step 5:** Commit `feature: add enterprise identity tables and per-enterprise run identity`.

### Task 2: Credentials

**Files:** Create `credentials.py`, `identity_limits.py` (the constants above); Modify `services/worker/pyproject.toml` (add `argon2-cffi>=23.1,<26`, then `uv lock`; never hand-edit `uv.lock`); Test `tests/test_credentials.py`.

**Produces:**
```python
def validate_password(password: str) -> None            # ValueError if shorter than MIN_PASSWORD_LENGTH or longer than 256
def hash_password(password: str) -> str                  # argon2id, library defaults
def verify_password(password: str, stored_hash: str) -> bool   # False on mismatch or malformed hash, never raises
def mint_token(prefix: str) -> str                       # prefix + secrets.token_urlsafe(32)
def hash_token(token: str) -> str                        # sha256 hex of the full token
def visible_prefix(token: str) -> str                    # first 12 characters
DUMMY_PASSWORD_HASH: str                                 # a valid argon2id hash computed once at import, for timing-equal failures
```

- [ ] **Step 1: Write failing tests:** `test_short_password_rejected` (11 chars raises `ValueError`, 12 passes); `test_hash_round_trip_and_unique_salt` (two hashes of one password differ, both verify, a wrong password fails); `test_verify_rejects_malformed_hash` (returns False for `"garbage"`); `test_tokens_are_prefixed_unique_and_hash_is_stable` (`mint_token("aw_live_")` starts with the prefix, two mints differ, `hash_token` is 64 hex chars and deterministic, `visible_prefix` is 12 chars).
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_credentials.py -v`; expect FAIL (module missing).
- [ ] **Step 3:** Implement with `argon2.PasswordHasher`; catch `argon2.exceptions.VerificationError`/`InvalidHashError` inside `verify_password`.
- [ ] **Step 4:** Run; expect PASS. Run `uv run ruff check services/worker`.
- [ ] **Step 5:** Commit `feature: add password hashing and token helpers for worker identity`; mention the new dependency in the commit body.

### Task 3: IdentityStore, part 1 (enterprises, users, invites, audit)

**Files:** Create `identity_store.py`; Test `tests/test_identity_store.py`. Style follows `PolicyStore`: constructor takes the `RunStore`; each method opens `self.store.connect()`.

**Consumes:** `credentials` (Task 2), tables (Task 1).

**Produces** (all return plain dicts; ids are `UUID`):
```python
class IdentityError(Exception): ...                 # base; subclasses below map to HTTP codes in Task 8
class NotFoundError(IdentityError)                  # 404
class ConflictIdentityError(IdentityError)          # 409 duplicate slug/email
class InviteInvalidError(IdentityError)             # 400: unknown, expired, used, or wrong email
class IdentityStore:
    def __init__(self, store: RunStore) -> None
    def create_enterprise(self, actor: UUID | None, name: str, slug: str) -> dict
    def set_enterprise_status(self, actor: UUID | None, enterprise_id: UUID, status: str) -> dict
    def list_enterprises(self) -> list[dict]          # each with run_count, last_run_at (live_runs by enterprise), user_count, active_key_count
    def create_invite(self, actor: UUID, email: str, role: str, enterprise_id: UUID | None) -> dict   # returns {"token": ..., "expires_at": ..., "email": ...}; token shown once
    def accept_invite(self, token: str, password: str) -> dict       # creates the user, marks invite used in one transaction; returns the user
    def create_platform_admin(self, email: str, password: str) -> dict   # for the CLI (Task 9); no invite
    def set_user_status(self, actor: UUID, user_id: UUID, status: str) -> dict   # deactivating also revokes that user's sessions
    def list_users(self, enterprise_id: UUID | None) -> list[dict]
    def record(self, conn, action: str, *, actor: UUID | None = None, enterprise_id: UUID | None = None, target: str | None = None, detail: dict | None = None) -> None   # inserts into audit_events inside the caller's transaction
    def audit(self, before: int | None, limit: int) -> dict          # {"events": [...], "next_cursor": int | None}, newest first
```
Emails are stored as given and compared with `lower()`. Invites for `enterprise_member` require an active enterprise; every mutating method writes an audit event in the same transaction (`enterprise.created`, `enterprise.status_changed`, `invite.created`, `invite.accepted`, `user.status_changed`).

- [ ] **Step 1: Write failing tests** (use `IdentityStore(client.app.state.store)`):
  - `test_create_enterprise_rejects_duplicate_slug`
  - `test_invite_accepts_once`: accept returns the user; a second accept with the same token raises `InviteInvalidError`.
  - `test_invite_expired_is_rejected`: create, then `UPDATE invites SET expires_at = now() - interval '1 second'`, accept raises `InviteInvalidError`.
  - `test_invite_email_case_cannot_create_second_account`: accept an invite for `A@x.com`, then an invite for `a@x.com` raises `ConflictIdentityError` at invite creation or acceptance.
  - `test_invite_for_suspended_enterprise_refused`
  - `test_deactivate_user_revokes_sessions` (create a session row directly; assert `revoked_at` is set after `set_user_status`).
  - `test_every_mutation_is_audited`: assert the action names above appear in `audit(None, 50)` in newest-first order and that no row's `detail` contains the invite token or any password.
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_identity_store.py -v`; expect FAIL.
- [ ] **Step 3:** Implement. Translate `psycopg.errors.UniqueViolation` to `ConflictIdentityError`. Validate the password with `credentials.validate_password` inside `accept_invite` and `create_platform_admin`.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feature: store enterprises, users, invites and audit events`.

### Task 4: IdentityStore, part 2 (login, sessions, SDK keys)

**Files:** Modify `identity_store.py`; Test `tests/test_identity_sessions.py`.

**Produces** (methods on `IdentityStore`):
```python
class AuthFailedError(IdentityError)                 # 401, one generic message for every login failure
class RateLimitedError(IdentityError)                # 429
def login(self, email: str, password: str) -> dict   # {"session_token", "expires_at", "user"}; writes audit "login.succeeded"/"login.failed"
def logout(self, session_token: str) -> None
def resolve_session(self, token: str) -> dict | None # user + enterprise status joined; touches last_seen_at; None if expired (absolute or idle), revoked or unknown
def create_key(self, actor: UUID, enterprise_id: UUID, name: str) -> dict    # {"key_id","token","visible_prefix"}; token returned once
def list_keys(self, enterprise_id: UUID) -> list[dict]                        # never includes hashes or tokens
def revoke_key(self, actor: UUID, key_id: UUID, enterprise_id: UUID | None) -> dict   # enterprise_id given = must belong to it, else NotFoundError
def resolve_key(self, token: str) -> dict | None     # key + enterprise status; updates last_used_at only if older than KEY_USED_UPDATE_SECONDS
```
`login` counts `login.failed` audit rows for `lower(email)` in `LOGIN_FAILURE_WINDOW_SECONDS`; at `LOGIN_FAILURE_LIMIT` it raises `RateLimitedError` before checking the password. For an unknown email or a deactivated user it still calls `verify_password(password, DUMMY_PASSWORD_HASH)` so failure timing matches.

- [ ] **Step 1: Write failing tests:** `test_login_failure_is_identical_for_unknown_email_and_wrong_password` (same exception type and message, and both audit `login.failed`); `test_login_rate_limit` (10 failures then the correct password raises `RateLimitedError`; an unrelated email still logs in); `test_session_expires_idle_and_absolute` (rewrite `last_seen_at`/`expires_at` via SQL, `resolve_session` returns None); `test_logout_revokes`; `test_deactivated_user_cannot_log_in`; `test_key_shown_once_and_stored_hashed` (the stored `key_hash` is not the token; `list_keys` output contains no `token`/`key_hash` field; `resolve_key(token)` works); `test_revoke_key_other_enterprise_is_not_found`; `test_resolve_key_last_used_is_coarse` (two resolves within the window leave `last_used_at` unchanged).
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_identity_sessions.py -v`; expect FAIL.
- [ ] **Step 3:** Implement the methods. Session creation inserts `hash_token(token)`; the token is returned only by `login`.
- [ ] **Step 4:** Run; expect PASS; run `uv run pytest services/worker/tests/test_identity_store.py -q`; expect PASS.
- [ ] **Step 5:** Commit `feature: add login, sessions and SDK keys to the identity store`.

### Task 5: Principals, scope and auth mode

**Files:** Create `auth.py`; Modify `app.py` (lifespan creates `app.state.identity = IdentityStore(app.state.store)` and `app.state.auth = AuthConfig.from_environ(os.environ)`); Modify `tests/conftest.py`; Test `tests/test_auth.py`.

**Produces:**
```python
@dataclass(frozen=True)
class Scope:
    kind: Literal["enterprise", "unassigned", "all"]
    enterprise_id: UUID | None = None
    def predicate(self, column: str = "enterprise_id") -> tuple[str, tuple[object, ...]]
        # enterprise -> (f"{column} = %s", (id,)); unassigned -> (f"{column} IS NULL", ()); all -> ("TRUE", ())

@dataclass(frozen=True)
class Principal:
    kind: Literal["member", "sdk_key", "platform_admin", "platform_service"]
    user_id: UUID | None
    enterprise_id: UUID | None
    key_id: UUID | None
    def read_scope(self, enterprise: str | None) -> Scope
        # member/sdk_key: always Scope("enterprise", own id), the argument is ignored.
        # platform_admin/service: None -> all; "unassigned" -> unassigned; a UUID string -> that enterprise; anything else -> ValueError
    def write_enterprise_id(self) -> UUID | None     # member/sdk_key: own id; platform principals: None

@dataclass(frozen=True)
class AuthConfig:
    mode: Literal["required", "open"]
    service_token: str | None
    @classmethod
    def from_environ(cls, environ) -> "AuthConfig"   # unknown mode raises ValueError at startup

def principal(request: Request) -> Principal         # FastAPI dependency
def require_platform(p: Principal = Depends(principal)) -> Principal   # platform_admin or platform_service, else 403
def require_admin(p: Principal = Depends(principal)) -> Principal      # platform_admin only, else 403
def require_session(p: Principal = Depends(principal)) -> Principal    # member or platform_admin (a human), else 403
```
Resolution order: no `Authorization` header -> `open` mode returns `platform_service`, `required` mode raises 401; a bearer equal to the service token (use `hmac.compare_digest`) -> `platform_service`; prefix `aw_sess_` -> `resolve_session`; prefix `aw_live_` -> `resolve_key`; anything else 401. A resolved suspended enterprise or deactivated user raises 403 `"Account suspended"`; 401 bodies never echo the token. In `open` mode a supplied valid token still resolves normally.

- [ ] **Step 1: Modify `conftest.py`:** the `client` fixture sets `AGENTWATCH_AUTH_MODE=open` (so every existing test runs unchanged); add fixtures `auth_client` (mode `required`, `AGENTWATCH_SERVICE_TOKEN` a `secrets.token_urlsafe(16)` value) and `tenants(auth_client)` that returns two enterprises each with one member session token and one SDK key, plus a platform-admin session token, built through `IdentityStore`.
- [ ] **Step 2: Write failing tests** in `test_auth.py` using a tiny test router mounted on `app` in the test (`GET /_test/who` returning the principal kind and scope): no header in required mode is 401 and in open mode is `platform_service`; each token kind resolves to the right principal; a wrong service token is 401 and the 401 body does not contain the token; suspended enterprise makes a previously valid session and key 403; revoked key 401; `Principal.read_scope` table for all four kinds including a member passing another enterprise's UUID (ignored); `AuthConfig.from_environ` rejects `AGENTWATCH_AUTH_MODE=sometimes`.
- [ ] **Step 3:** Run `uv run pytest services/worker/tests/test_auth.py -v`; expect FAIL.
- [ ] **Step 4:** Implement `auth.py`; wire `app.state.identity`/`app.state.auth` in `lifespan`.
- [ ] **Step 5:** Run `uv run pytest services/worker/tests -q`; expect the baseline count plus the new tests, all PASS.
- [ ] **Step 6:** Commit `feature: resolve principals and tenant scope for worker requests`.

### Task 6: Tenant-scoped live runs

**Files:** Modify `live_store.py`, `live_api.py`; Test `tests/test_tenancy_live.py`.

**Consumes:** `Scope`, `Principal` (Task 5).

**Produces:** every `LiveStore` public method takes `scope: Scope` (keyword) and `create` also takes `enterprise_id: UUID | None`:
```python
def create(self, registration: RunCreate, enterprise_id: UUID | None) -> dict
def ingest(self, run_id: UUID, batch: LiveBatch, scope: Scope) -> dict
def change(self, run_id: UUID, change: RunChange, scope: Scope) -> dict
def get(self, run_id: UUID, after: int = 0, limit: int = 256, *, scope: Scope) -> dict
def list_runs(self, before: int | None, limit: int, *, scope: Scope) -> dict
@staticmethod def lock(conn, run_id, scope: Scope) -> dict      # adds the scope predicate to the SELECT ... FOR UPDATE
def require_in_scope(self, run_id: UUID, scope: Scope) -> None   # MissingRunError when outside scope; reused by Task 7
```
`create` looks up `WHERE request_id=%s AND enterprise_id IS NOT DISTINCT FROM %s` and inserts `enterprise_id`. Routes depend on `principal` and pass `p.read_scope(enterprise)` / `p.write_enterprise_id()`, where `enterprise: str | None = Query(None)` is read only for platform principals. Bad `enterprise` value is 422. Internal callers `live_features.py` and `attribution_store` keep working on unscoped paths because they run after an authorized request or offline; do not add scope parameters to them.

- [ ] **Step 1: Write failing tests** with the `tenants` fixture (helper: `post(token, path, json)`):
  - `test_same_request_id_in_two_enterprises_makes_two_runs`; and a replay inside one enterprise returns `created: False` with the same run id (idempotent), and a replay with a different registration still returns 409.
  - `test_other_enterprise_run_looks_missing_everywhere`: for enterprise B's token against enterprise A's run id: `GET /v1/live/runs/{id}`, `POST .../records`, `POST .../state` all return exactly the response of a random UUID (same status and body).
  - `test_list_runs_only_shows_own_runs`, including pagination cursor never crossing enterprises.
  - `test_sdk_key_records_under_its_enterprise_and_member_sees_it`.
  - `test_platform_admin_lists_all_and_filters_by_enterprise_and_unassigned`.
  - `test_service_registered_runs_are_unassigned_and_hidden_from_enterprises`.
  - `test_suspension_blocks_in_flight_run_without_altering_evidence`: register, ingest one batch, suspend, next batch is 403, reactivate, the stored run snapshot equals the pre-suspension snapshot plus nothing, and ingest then succeeds.
  - `test_unauthenticated_live_calls_are_401_in_required_mode`.
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_tenancy_live.py -v`; expect FAIL.
- [ ] **Step 3:** Implement. Keep the advisory lock `730502` in `create`.
- [ ] **Step 4:** Run the new file and `uv run pytest services/worker/tests/test_live_api.py services/worker/tests/test_live_audit.py -q`; expect PASS (old tests run in open mode).
- [ ] **Step 5:** Commit `feature: scope live runs to the calling enterprise`.

### Task 7: Scoped policy link, attribution and legacy runs

**Files:** Modify `policy_store.py`, `policy_api.py`, `attribution_store.py`, `attribution_api.py`, `store.py`, `app.py`; Test `tests/test_tenancy_other_routes.py`.

**Produces:**
- `PolicyStore.run_policy(run_id, scope: Scope)` and `AttributionStore.page(run_id, after, limit, scope: Scope)` call `LiveStore.require_in_scope` first (raise `MissingRunError`), so the existing 404 mapping applies.
- `GET /v1/live/runs/{run_id}/policy` and the attribution page route use `principal`; policy reads for targets (`GET /v1/policies/...`) and `POST` changes use `require_platform`; the attribution model status route (`get_model_status`) uses `require_platform`.
- Legacy `RunStore.ingest/list_runs/get/append_telemetry/artifact` and their `/v1/runs*` routes in `app.py` use `require_platform`. They keep inserting `enterprise_id` NULL.

- [ ] **Step 1: Write failing tests:** member and SDK key get 403 on `POST /v1/policies/{target}`, on `GET /v1/policies/...` targets and on the model-status route; platform admin and service get 200; another enterprise's run id on `.../policy` and on the attribution route is byte-identical to a random UUID's 404; a member sees the policy link and attributions of their own run (use a run closed through the fixture's existing live evidence helpers in `test_attribution_api.py`); `/v1/runs`, `/v1/runs/{id}` and artifacts are 403 for members/keys and 200 for platform principals; export and artifact downloads never return a run outside scope.
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_tenancy_other_routes.py -v`; expect FAIL.
- [ ] **Step 3:** Implement. Background `attribute_after_ingest` remains unscoped because it only receives run ids the scoped write just authorized.
- [ ] **Step 4:** Run `uv run pytest services/worker/tests -q`; expect all PASS with no skips caused by this change.
- [ ] **Step 5:** Commit `feature: restrict policy, attribution and legacy run routes by principal`.

### Task 8: Identity HTTP routes

**Files:** Create `identity_api.py`; Modify `app.py` (include the router; add `/v1/auth/` and `/v1/admin/` and `/v1/enterprise/` to `LIVE_API_PREFIXES` so validation errors and storage failures never echo bodies); Test `tests/test_identity_api.py`.

**Produces** (JSON; errors `{"detail": "..."}`):

| Route | Guard | Behaviour |
|---|---|---|
| `POST /v1/auth/login` `{email, password}` | none | `{session_token, expires_at, user}`; failure 401 `"Invalid email or password"` for every cause; 429 when rate limited |
| `POST /v1/auth/logout` | `require_session` | revokes the presented session; 204 |
| `POST /v1/auth/accept-invite` `{token, password}` | none | creates the user and a session, returns as login; 400 `"Invite is invalid or expired"` |
| `GET /v1/auth/me` | `require_session` | user, enterprise (id, name, status) |
| `GET/POST /v1/admin/enterprises`, `PATCH /v1/admin/enterprises/{id}` `{status}` | `require_admin` | list with stats; create `{name, slug}`; suspend/reactivate |
| `GET /v1/admin/users?enterprise=`, `PATCH /v1/admin/users/{id}` `{status}` | `require_admin` | |
| `POST /v1/admin/invites` `{email, role, enterprise_id}` | `require_admin` | returns the invite token once |
| `POST /v1/admin/keys/{key_id}/revoke` | `require_admin` | any enterprise's key |
| `GET /v1/admin/audit?before=&limit=` | `require_admin` | cursor page |
| `GET/POST /v1/enterprise/keys`, `POST /v1/enterprise/keys/{key_id}/revoke` | member only (`require_session` and an enterprise) | own enterprise only; foreign key id is 404 |

Request models use `extra="forbid"`, bounded string lengths (name/slug 1-80, email 3-254, key name 1-80), and `slug` matching `^[a-z0-9][a-z0-9-]{1,38}$`. `IdentityError` subclasses map to 404/409/400/401/429 through one exception handler.

- [ ] **Step 1: Write failing tests:** full flow `admin creates enterprise -> invite -> accept -> login -> create key -> key records a run -> member sees it`; `test_login_failure_body_is_identical`; `test_members_cannot_reach_admin_routes` (403 on each admin route); `test_foreign_key_revoke_is_404`; `test_no_secret_appears_in_any_response_or_log`: capture `caplog` and every response body in the flow and assert neither the passwords, session tokens, invite tokens nor key tokens appear except in the single response that mints them; `test_validation_errors_do_not_echo_passwords` (422 on a short password carries no input value); `test_platform_admin_cannot_use_enterprise_key_routes` (403).
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_identity_api.py -v`; expect FAIL.
- [ ] **Step 3:** Implement routes as thin handlers over `IdentityStore`.
- [ ] **Step 4:** Run `uv run pytest services/worker/tests -q`; expect all PASS.
- [ ] **Step 5:** Commit `feature: expose sign-in, admin and SDK key routes in the worker API`.

### Task 9: First platform admin command

**Files:** Create `identity_cli.py` (module run as `python -m agentwatch_worker.identity_cli create-admin --email EMAIL`); Modify `Makefile` (`create-admin` target, quoted paths per the repository's known path-space issue); Test `tests/test_identity_cli.py`.

**Produces:** `def main(argv: list[str], environ: Mapping[str, str], prompt: Callable[[str], str]) -> int`. The password comes from `AGENTWATCH_ADMIN_PASSWORD` or a `getpass` prompt (the `prompt` argument), never from argv. Exit code 0 on success; 1 with a stderr message when the password is invalid or the email exists. It runs `RunStore.migrate()` first and calls `IdentityStore.create_platform_admin`. No default account exists anywhere.

- [ ] **Step 1: Write failing tests:** creates an admin who can then `login`; a second run with the same email exits 1; an 11-character password exits 1 and stores nothing; the password never appears in stdout/stderr.
- [ ] **Step 2:** Run `uv run pytest services/worker/tests/test_identity_cli.py -v`; expect FAIL.
- [ ] **Step 3:** Implement `main` and the `if __name__` entry using `AGENTWATCH_TEST_DATABASE_URL`-independent `DATABASE_URL`.
- [ ] **Step 4:** Run; expect PASS.
- [ ] **Step 5:** Commit `feature: add a command to create the first platform admin`.

### Task 10: Contracts, docs and verification

**Files:** Create `api/openapi/identity.json` (generated from FastAPI's schema for the identity routes, same way `live.json` is produced; follow the existing export script `export_live_contracts.py`, extend it rather than adding a second generator); Create `docs/adr/0016-worker-owns-identity-and-tenancy.md` (follow `docs/adr/README.md`; content: the three approaches and the reasons from the spec); Modify `.env.example` (placeholders for `AGENTWATCH_AUTH_MODE=open`, `AGENTWATCH_SERVICE_TOKEN=`, `AGENTWATCH_ADMIN_PASSWORD=` with comments), `Makefile` (`dev-worker` exports `AGENTWATCH_AUTH_MODE=open`), `docs/live-ingestion.md` and `docs/ingestion-api.md` (replace the "without authentication" statements with the new auth modes, headers and 404/403 behaviour), `docs/project-checklist.md` (dated entry: what is verified, what is not; unverified items stay open); Modify `api/openapi/live.json` if the live routes' documented errors change (401/403).

- [ ] **Step 1:** Regenerate contracts with the existing script; `git diff api/openapi` shows only the intended changes.
- [ ] **Step 2:** Write the ADR and docs. State plainly that the web pages, SDK key header and enterprise Home are not part of this PR.
- [ ] **Step 3:** Run the full baseline from `.github/workflows/ci.yaml`: `uv run ruff check .`, `uv run ruff format --check` on touched files, `uv run pytest` with `AGENTWATCH_TEST_DATABASE_URL` set (no database skips), `docker compose -f deploy/compose/compose.yaml config --quiet`. Expected: all pass; record counts in the PR.
- [ ] **Step 4:** Smoke by hand against `make dev-worker` with a throwaway database: create the admin, log in with `curl`, create an enterprise, invite, accept, create a key, register a run with the key, confirm another enterprise's session gets 404 for it. Save the transcript command list (without secrets) in the PR description.
- [ ] **Step 5:** `git diff origin/main...HEAD` and `git log --oneline origin/main..HEAD` review; sync `origin/main` (merge, not rebase); open the PR titled `feature: enterprise identity and tenant isolation in the worker`. Describe shared-interface changes: migration `0007`, new `/v1/auth`, `/v1/admin`, `/v1/enterprise` routes, `Authorization` required by default, `AGENTWATCH_AUTH_MODE`, per-enterprise `request_id`, new dependency `argon2-cffi`; list consumers affected (web server fetches, agent CLI, SDK) and the merge order (this PR first).

## Self-review

- **Spec coverage:** data model (T1), passwords/sessions/invites/keys/first admin (T2-4, 9), four principals and route rules incl. policy writes, attribution, legacy runs, suspension and audit (T5-8), existing history unassigned and not rewritten (T1, T6), ADR/OpenAPI/docs (T10). Not in this PR by design: web pages, SDK header and `model` label, wheel download, enterprise Home, run assignment to an enterprise (also its audit event), the `/v1/auth` cookie handling (the Next.js server holds the session token in PR 2).
- **Names consistent:** `Scope`, `Principal`, `IdentityStore`, `require_in_scope`, `AuthConfig` are defined once and reused with the same signatures.
- **Known risks for the executor:** the auto-generated name of the old `request_id` unique constraint (read it from `\d live_runs`); `uv lock` for `argon2-cffi` must be run, not hand-edited; the repository path contains a space, so run `make` targets with the quoting noted in `pipelines/README.md` or from a space-free worktree.
