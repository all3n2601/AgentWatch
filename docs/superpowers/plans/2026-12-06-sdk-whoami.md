# SDK "who am I" Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `GET /v1/live/whoami` and `LiveClient.whoami()` report the principal, enterprise and key the worker resolves for the presented credential.

**Architecture:** The worker already resolves a `Principal` per request (`auth.principal`). A second router in `live_api.py` (prefix `/v1/live`, because the existing router's prefix is `/v1/live/runs`) turns that principal into a `WhoAmI` response, looking up names through one new `IdentityStore.describe_key` for keys and the existing `describe_user` for sessions. Response models live in the Python SDK's `live.py`, like every other live response, and the exporter regenerates `api/openapi/live.json` and the TypeScript types.

**Tech Stack:** FastAPI, psycopg, pydantic, pytest (worker); stdlib `urllib` (SDK).

**Spec:** `docs/superpowers/specs/2026-12-06-sdk-whoami-design.md`

## Global Constraints

- The response never carries a token or its hash.
- A revoked or unknown key stays `401`, a suspended enterprise stays `403`; `whoami` adds no new way past them.
- Credential resolution stays in `auth.py`; `whoami` reads the resolved `Principal`.
- The API change is additive and ships with `api/openapi/live.json`, the TypeScript types, the SDK README and `docs/enterprise-accounts.md`.
- Branch `feature/sdk-whoami`; commit titles `<type>: <specific change>`; no co-author trailer or PR footer (repo memory).
- PostgreSQL tests need `AGENTWATCH_TEST_DATABASE_URL` pointing at a dedicated test database (see `.github/workflows/ci.yaml`); skipped database tests are incomplete verification.

## Review Focus

- Unknown `aw_live_...` bearer in open mode: expect `401`, not `platform_service`.
- Member session calling `whoami`: enterprise filled, `key` null.
- Key revoked between auth and lookup (`describe_key` returns None): expect `401`.
- Response body contains no `token`, `key_hash` or the full key text; header `Cache-Control: no-store` is set.
- SDK `whoami()` against a `401`/redirect behaves like every other client call (`AgentWatchAuthError`, key not forwarded).

---

### Task 1: Worker endpoint and response models

**Files:**
- Modify: `packages/sdk-python/src/agentwatch_sdk/live.py` (add models beside `RunStateCounts`)
- Modify: `services/worker/src/agentwatch_worker/identity_store.py` (add `describe_key` near `resolve_key`, line ~1063)
- Modify: `services/worker/src/agentwatch_worker/live_api.py` (add `whoami_router`)
- Modify: `services/worker/src/agentwatch_worker/app.py:65` (include it)
- Modify: `services/worker/src/agentwatch_worker/export_live_contracts.py` (`openapi_document` routes)
- Regenerate: `api/openapi/live.json`, `packages/sdk-typescript/src/live.ts`
- Test: `services/worker/tests/test_whoami.py`

**Interfaces:**
- Produces (SDK `live.py`, all `ResponseModel`):
  - `WhoAmIEnterprise(enterprise_id: UUID, name: str, status: Literal["active", "suspended"])`
  - `WhoAmIKey(key_id: UUID, name: str, visible_prefix: str)`
  - `WhoAmI(kind: Literal["sdk_key", "platform_service", "platform_admin", "member"], enterprise: WhoAmIEnterprise | None, key: WhoAmIKey | None)`
- Produces: `IdentityStore.describe_key(key_id: UUID) -> dict | None` returning `key_id, name, visible_prefix, enterprise_id, enterprise_name, enterprise_status` for a non-revoked key.
- Produces: `whoami_router` in `live_api.py`, route `GET /v1/live/whoami` returning `WhoAmI`, with the same `AUTH_ERRORS` responses as `router`.

- [ ] **Step 1: Write failing tests in `test_whoami.py`** using the `auth_client`, `tenants`, `registration` fixtures (see `test_tenancy_live.py` for `bearer`). Tests: `test_key_reports_its_enterprise_and_key` (first tenant's `key_token`: `kind == "sdk_key"`, `enterprise.enterprise_id == str(tenants.first.enterprise_id)`, `key.key_id == str(tenants.first.key_id)`, `key.visible_prefix` is a prefix of the token); `test_member_session_reports_enterprise_without_key`; `test_service_token_reports_platform_service_without_enterprise`; `test_revoked_key_is_401`; `test_suspended_enterprise_key_is_403`; `test_missing_credential_is_401_in_required_mode`; `test_open_mode_without_credential_is_platform_service` and `test_open_mode_unknown_key_is_401` (use the open-mode client fixture in `conftest.py`); `test_response_has_no_secret_material` (body text lacks the token, `"token"` and `"key_hash"`; `Cache-Control` is `no-store`). Revoke and suspend through the `IdentityStore` methods the existing `test_credentials.py` and `test_identity_store.py` already use.
- [ ] **Step 2: Run** `cd services/worker && uv run pytest tests/test_whoami.py -v`. Expected: FAIL (404 on `/v1/live/whoami`).
- [ ] **Step 3: Add the three models** to `live.py` with the signatures above and a docstring saying `enterprise` is null for the platform service (its runs are unassigned).
- [ ] **Step 4: Implement `IdentityStore.describe_key(key_id)`** as one `SELECT` joining `api_keys` to `enterprises` with `revoked_at IS NULL`, parameterized, like `resolve_key`.
- [ ] **Step 5: Implement `whoami_router` and `whoami(request, response, caller) -> WhoAmI`** in `live_api.py`: for `kind == "sdk_key"` use `describe_key` (None means `raise unauthenticated()`); for `member` and `platform_admin` use `describe_user(caller.user_id)` (None means `unauthenticated()`; admin's enterprise may be null); otherwise `enterprise=None, key=None`. Set the `NO_STORE` headers from `identity_api` on the response. Include the router in `app.py` and add `*whoami_router.routes` to the `routes=` of `openapi_document()`.
- [ ] **Step 6: Regenerate contracts** with `uv run python -m agentwatch_worker.export_live_contracts` from the repo root; commit the changed `api/openapi/live.json` and `live.ts`.
- [ ] **Step 7: Run** `uv run pytest services/worker/tests/test_whoami.py services/worker/tests/test_live_contracts.py services/worker/tests/test_tenancy_other_routes.py -v` with the test database set. Expected: PASS, none skipped.
- [ ] **Step 8: Commit** `feature: add GET /v1/live/whoami`.

### Task 2: SDK client, example and docs

**Files:**
- Modify: `packages/sdk-python/src/agentwatch_sdk/client.py` (add `whoami`)
- Modify: `packages/sdk-python/src/agentwatch_sdk/__init__.py` (export `WhoAmI`)
- Modify: `packages/sdk-python/examples/record_run.py`
- Modify: `packages/sdk-python/README.md`, `docs/enterprise-accounts.md`, `docs/ingestion-api.md` (route table, line ~115)
- Test: `services/worker/tests/test_sdk_client.py`

**Interfaces:**
- Consumes: `WhoAmI` from Task 1.
- Produces: `LiveClient.whoami(self) -> WhoAmI` (`GET /v1/live/whoami` through `_request`).

- [ ] **Step 1: Write failing tests** in `test_sdk_client.py`: `test_whoami_sends_bearer_and_parses` (fake server with a `WhoAmI` JSON body; assert path `/v1/live/whoami`, the bearer header, and parsed `kind`/`enterprise.name`); `test_whoami_401_raises_auth_error`; plus one round trip against the real worker app using the existing worker fixture in that file, asserting `LiveClient(url, api_key=tenant_key).whoami().enterprise.enterprise_id`.
- [ ] **Step 2: Run** `uv run pytest services/worker/tests/test_sdk_client.py -k whoami -v`. Expected: FAIL (`AttributeError: whoami`).
- [ ] **Step 3: Implement `LiveClient.whoami`** and export `WhoAmI` from `agentwatch_sdk`.
- [ ] **Step 4: Update `record_run.py`** to call `client.whoami()` first and print `Recording as <kind>, enterprise <name or "none (runs are unassigned)">` before registering; `AgentWatchAuthError` handling stays as is.
- [ ] **Step 5: Update docs:** README gets a "Check which enterprise a key records into" snippet under Authenticate; `enterprise-accounts.md` SDK key section and the `ingestion-api.md` route table gain the `whoami` row (all principals; reports the resolved identity).
- [ ] **Step 6: Run the full verification baseline** from `.github/workflows/ci.yaml` for touched areas: `uv run ruff check .`, `uv run pytest` (test database set), `pnpm typecheck`. Expected: all pass; report any pre-existing failure separately.
- [ ] **Step 7: Commit** `feature: add LiveClient.whoami and show it in the SDK example`.
