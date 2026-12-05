# SDK API key, model label and wheel download Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An enterprise can download the Python SDK from Settings, give it an SDK key, and record runs that carry an optional `model` label and land under its enterprise.

**Architecture:** The SDK's `LiveClient` sends an optional bearer key (argument or `AGENTWATCH_API_KEY`) and raises an actionable, key-free error on 401/403. `RunCreate` gains an optional `model` label, additive and omitted when unset exactly like `sampling_interval_seconds`, so older producers and idempotent retries are byte-identical. A reproducible wheel is built at release time by one `make` target into a gitignored directory with a manifest; the web app reads that directory, verifies the SHA-256 on every download, and serves it from a session-guarded route.

**Tech Stack:** Python 3.13 (hatchling wheel, uv build, pydantic 2.12, stdlib urllib), FastAPI worker, Next.js 16 route handlers and Server Components, node:test, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-02-enterprise-accounts-design.md` ("SDK download", "Enterprise Home" for the `model` label). Builds on PR 2 (`feature/enterprise-web-admin`, Settings tabs, `guardedRoute`, member key manager) and PR 1 (identity API, ADR 0016).

**Branch:** `feature/enterprise-sdk-download`, stacked on the unmerged `feature/enterprise-web-admin`. Merge order: PR 1, PR 2, this.

## Global Constraints

- The API key is a bearer credential: `Authorization: Bearer <key>`. Source order: constructor argument, then `AGENTWATCH_API_KEY`, else no header (open-mode and legacy behaviour unchanged). The same variable carries the platform service token for the project's own producers (agent CLI, demos).
- The key never appears in `repr`, `str`, exception messages, tracebacks the SDK builds, logs, docs examples, or test output. A key containing whitespace, control or non-ASCII characters is rejected at construction (header injection).
- 401/403 raise an SDK error that names the status, says the key was rejected or lacks access, and points to `AGENTWATCH_API_KEY` and the Settings page; it subclasses `urllib.error.HTTPError` so existing handlers (`services/agent/.../delivery.py` retry/`LiveRejectedError` logic) keep working unchanged.
- `model`: optional, bounded identifier-style text (reuse the existing `Identifier`-like constraint and its limits where they fit), no control characters; `Field(default=None, exclude_if=lambda v: v is None)` so unset registrations serialize byte-identically to rows stored before the field existed. A retry that differs only in `model` is a conflict (409), like any other registration field. Runs without a label are shown as "no model recorded" later (PR 4); the SDK and worker never guess a label.
- Wheel: built from `packages/sdk-python` with `uv build --package agentwatch-sdk --wheel`, reproducible (same inputs give the same SHA-256; `SOURCE_DATE_EPOCH` fixed from the commit), versioned (one source of truth for the version; a test fails if `pyproject.toml` and `agentwatch_sdk.__version__` disagree), output in the gitignored `dist/sdk/` with a `manifest.json` (`filename`, `version`, `sha256`, `size_bytes`, `requires_python`, `built_from_commit`). No wheel binary is committed.
- Web: the download route uses `guardedRoute("session", ...)` (any signed-in role); it re-hashes the wheel against the manifest on every request and refuses (503, JSON error) on a mismatch, missing file or unparseable manifest; the served filename comes from a strict pattern, never from raw manifest text; `Cache-Control: no-store`; the wheel directory env var is `AGENTWATCH_SDK_DIR` (default `../../dist/sdk`, added to `ROOT_ENV_KEYS`, placeholder in `.env.example`).
- Settings: a new member "SDK" tab (id `sdk`) next to Account and SDK keys; unavailable/empty states are distinct (no wheel built on this server vs. integrity failure); the install and first-run snippets shown are the real example file's content, kept identical by a test.
- `apps/web/AGENTS.md` and root `AGENTS.md` apply (responsive 360-390/768/1280, 44px targets, honest unavailable states, no new dependencies, document shared interfaces, never claim unrun checks). No Claude/Anthropic attribution in commits.

## Review Focus

- A wrong or revoked key: the error is actionable and contains neither the key nor its prefix beyond what the worker already returns; a key with a trailing newline (common when pasted from a file) is rejected with a clear message rather than sent.
- `model` conflict semantics: same `request_id`, different `model` returns 409; an old producer's registration (no `model`) retried after the upgrade is still a 200 idempotent hit; a `model` containing control characters or exceeding the limit is a 422.
- Tampered or truncated wheel on disk, manifest naming `../../etc/passwd`, manifest missing or malformed JSON, wheel directory absent: the route answers 503 with an actionable JSON error, the Settings tab shows the right unavailable state, nothing crashes the page.
- The download route without a session is 401 (not a redirect to HTML); with a suspended account 403.
- Snippet drift: the code shown in Settings must be the code that was actually run against a real worker.

---

### Task 1: SDK key, `model` label and key-free auth errors

**Files:**
- Modify: `packages/sdk-python/src/agentwatch_sdk/client.py`, `live.py`, `__init__.py` (export `AgentWatchAuthError`); `services/worker/src/agentwatch_worker/export_live_contracts.py` only if models are listed there; regenerated: `api/openapi/live.json`, `packages/sdk-typescript/src/live.ts`
- Modify: `services/agent/src/agentwatch_agent/runner.py` (send `model` from the run's configured model name), `services/worker/src/agentwatch_worker/attribution_latency.py` (its `HttpTransport` sends the bearer from `AGENTWATCH_API_KEY`)
- Create: `packages/sdk-python/examples/record_run.py` (a complete, minimal run: register, one step, finish; reads `AGENTWATCH_API_URL` and `AGENTWATCH_API_KEY`; `--model` optional), `packages/sdk-python/README.md`
- Modify docs: `docs/live-ingestion.md` (registration field + producer snippet), `docs/ingestion-api.md` (bearer key for SDK), `docs/enterprise-accounts.md` (remove "no in-repo client sends credentials" limit and mention the SDK), `docs/adr/0016-worker-owns-identity-and-tenancy.md` gap 9, `docs/gpu-measurement-access.md`, `docs/attribution-serving.md`, `Makefile` target comment (line 182), `deploy/diagnostics/gpu-sampled-llm-run.sh`, `.env.example`, `docs/project-checklist.md`
- Test: `services/worker/tests/test_live_api.py` and `test_live_contracts.py` (mirror the `sampling_interval_seconds` tests), `services/worker/tests/test_sdk_client.py` (new: SDK against a real in-process or uvicorn worker in `required` mode with a key created through the store; fake-header server for unit cases), `services/agent/tests/test_live_integration.py` and runner tests

**Interfaces:**
- Produces: `LiveClient(base_url: str, timeout_seconds: float = 10, api_key: str | None = None)`; `class AgentWatchAuthError(urllib.error.HTTPError)` with `.status: int`; `RunCreate.model: Identifier | None`.
- Consumes: PR 1 `Authorization: Bearer aw_live_...` handling in the worker; PR 2 key creation (`IdentityStore.create_key`) for tests.

- [ ] **Step 1: Write failing tests.** `test_client_sends_bearer_from_argument_and_env` (argument wins over `AGENTWATCH_API_KEY`; none -> no `Authorization` header). `test_key_is_never_in_repr_or_errors` (repr/str of the client, the raised `AgentWatchAuthError`, and its `__cause__` chain contain no part of the key). `test_key_with_newline_or_non_ascii_is_rejected_at_construction`. `test_401_and_403_raise_auth_error_naming_the_variable_not_the_key` and that it is an `HTTPError` (agent delivery tests still pass). Worker: `test_registration_with_model_round_trips_and_appears_in_summary_and_snapshot`; `test_unset_model_is_omitted_and_stored_registration_is_byte_identical`; `test_same_request_id_different_model_is_409`; `test_model_with_control_characters_or_over_limit_is_422`; `test_sdk_key_registers_run_under_its_enterprise` (end to end through `LiveClient` and a real worker in required mode: another enterprise cannot read it, the platform admin sees it under that enterprise).
- [ ] **Step 2: Run; expect FAIL** (`uv run pytest services/worker/tests/test_sdk_client.py services/worker/tests/test_live_api.py -q` with `AGENTWATCH_TEST_DATABASE_URL` as in CI; use the dedicated test database `agentwatch_test_web`).
- [ ] **Step 3: Implement** `LiveClient.__init__` key handling and `_request` header; map `HTTPError` 401/403 to `AgentWatchAuthError` (chain without leaking the request headers); add `RunCreate.model`; regenerate contracts with `uv run python -m agentwatch_worker.export_live_contracts`; add the example script and README; the agent runner passes the model label; replace every "client sends no credential" statement in the listed docs/scripts with how to supply the key.
- [ ] **Step 4: Run the full worker and agent suites and `uv run ruff check .`; expect PASS.** Commit `feature: let the SDK send an API key and a model label`.

### Task 2: Reproducible SDK wheel and manifest

**Files:**
- Create: `scripts/build-sdk-wheel.sh` (or a Python script under `scripts/` if the repo prefers; follow existing script conventions), `services/worker/tests/test_sdk_wheel.py` (or `packages/sdk-python` tests location chosen by the repo's pytest config)
- Modify: `Makefile` (`sdk-wheel` target and `.PHONY`), `.gitignore` (confirm `dist/` covers `dist/sdk/`), `packages/sdk-python/src/agentwatch_sdk/__init__.py` / `pyproject.toml` (single version source if hatch supports `[tool.hatch.version]` from `__init__.py`; otherwise a parity test), `docs/enterprise-accounts.md` (operator step: build the wheel at release time, mount `AGENTWATCH_SDK_DIR`), `.env.example` (`AGENTWATCH_SDK_DIR`)

**Interfaces:**
- Produces: `make sdk-wheel` writes `dist/sdk/agentwatch_sdk-<version>-py3-none-any.whl` and `dist/sdk/manifest.json` with the keys named in Global Constraints; exit non-zero with a clear message when `uv` is missing. The wheel filename matches `^agentwatch_sdk-[0-9A-Za-z.+!_-]+-py3-none-any\.whl$`.

- [ ] **Step 1: Failing tests.** `test_wheel_build_is_reproducible` (two builds in different temp dirs with the same `SOURCE_DATE_EPOCH` give the same SHA-256), `test_manifest_matches_wheel` (sha256, size, version, requires_python equal the wheel's metadata), `test_version_has_one_source` (pyproject version == `agentwatch_sdk.__version__` == wheel `Version`), `test_wheel_contains_only_the_sdk_package` (no tests, no `.pyc`, no secrets), `test_wheel_installs_and_imports_in_a_clean_venv` (create a temp venv with uv, install the wheel only, import `agentwatch_sdk`, assert `LiveClient` and `RunCreate` exist and `__version__` matches).
- [ ] **Step 2: Run; expect FAIL.** Implement the script and Makefile target (`SOURCE_DATE_EPOCH` from `git log -1 --format=%ct` unless already set; build into a temp dir then move atomically so a half-written wheel is never served).
- [ ] **Step 3: Run the tests; expect PASS** (they need `uv` and may need network for the clean-venv install of pydantic: if the sandbox is offline, install with `--no-deps` and import only what needs no dependency, or reuse the already-synced cache via `uv pip install --offline`; say which in the report; a skipped test is a gap).
- [ ] **Step 4: Commit** `feature: build a reproducible SDK wheel with an integrity manifest`.

### Task 3: Web download route, Settings SDK tab and real-wheel check

**Files:**
- Create: `apps/web/lib/sdk-wheel-core.ts` (parse and validate the manifest, strict filename pattern, hash and compare, result union `{ok:true,...}|{ok:false,kind:"not_built"|"integrity"|"unreadable"}`), `apps/web/lib/sdk-wheel.ts` (server-only binding reading `AGENTWATCH_SDK_DIR`), `apps/web/app/api/sdk/wheel/route.ts`, `apps/web/components/pages/settings/sdk-panel.tsx`, `apps/web/lib/sdk-snippets.ts` (the install and first-run text, sourced from the example file by a build-safe constant plus a drift test)
- Modify: `apps/web/components/pages/settings/sections.ts` (add `{id:"sdk", label:"SDK", ...}` to `ACCOUNT_TABS`), `apps/web/app/(workspace)/settings/page.tsx` (`memberTabs` positional destructuring), `settings-form.tsx` (`AccountTab` union), `settings-page.ts` copy, `apps/web/next.config.ts` (`ROOT_ENV_KEYS` += `AGENTWATCH_SDK_DIR`), `apps/web/tests/guard-coverage.test.ts` (expect the new route guarded), e2e fixtures (`apps/web/e2e/fixture-*.ts`, `auth.spec.ts` or a new `sdk.spec.ts`: tiny fake wheel and manifest written to a temp `AGENTWATCH_SDK_DIR` for the auth web server only)
- Modify docs: `docs/enterprise-accounts.md` (what the SDK tab shows, where the wheel comes from, integrity behaviour), `docs/project-checklist.md`, ADR 0016 cross-link if needed

**Interfaces:**
- Consumes: Task 2 manifest and wheel; PR 2 `guardedRoute`, `requirePageSession`, Settings tab plumbing and the member key manager (tab id `keys`).
- Produces: `readSdkWheel(dir: string): Promise<SdkWheelResult>`; `GET /api/sdk/wheel` -> 200 body = wheel bytes with `Content-Type: application/octet-stream`, `Content-Disposition: attachment; filename="<validated>"`, `X-Content-SHA256: <hex>`, `Cache-Control: no-store`; failures are JSON `{error, kind}` with 503 (integrity/not_built/unreadable). The SDK tab shows version, Python requirement, SHA-256 (selectable and copy button), download link, install command (`pip install ./<filename>` and `uv pip install ./<filename>`), "record your first run" steps (create a key on the SDK keys tab, export `AGENTWATCH_API_KEY` and `AGENTWATCH_API_URL`, run the example), each snippet with a copy button, and a link to the keys tab.

- [ ] **Step 1: Failing tests (node:test).** `readSdkWheel`: valid dir ok; manifest filename `../x.whl` or not matching the pattern -> `integrity`; hash mismatch -> `integrity`; missing dir/manifest -> `not_built`; malformed JSON or wrong shape -> `unreadable`. Route: no session 401 JSON, suspended 403, member 200 with the exact bytes and headers, integrity failure 503 and no body bytes leaked, `?filename=` or any query input has no effect. Snippet drift: `sdk-snippets` first-run text equals `packages/sdk-python/examples/record_run.py` (read by the test from the repo).
- [ ] **Step 2: Run; expect FAIL.** Implement per Interfaces. The panel is a Server Component with a small client island for copy buttons; states: not built ("The SDK package has not been built on this server. Ask your administrator."; admins also see `make sdk-wheel`), integrity failure (no download link, explanation), ready. 44px targets, long hashes wrap or scroll in a labelled region.
- [ ] **Step 3: e2e.** Member signs in (auth project), opens Settings > SDK, sees the version and SHA-256, downloads the wheel and the downloaded bytes' SHA-256 equals the displayed one; with the wheel directory pointing at a tampered file the route answers 503 and the tab shows the integrity state; unauthenticated GET is 401. Viewports 390/768/1280 and 200% zoom for the SDK tab, axe clean.
- [ ] **Step 4: Real-wheel verification (required).** `make sdk-wheel`; throwaway Postgres database; worker in `required` mode; web production build with `AGENTWATCH_SDK_DIR=dist/sdk`; as an invited member download the wheel through the browser, install it into a fresh venv, run the example with a freshly created SDK key and a `--model` label against the worker, and confirm the run appears only under that enterprise (a second enterprise's member and the unscoped runs list do not show it; the admin sees it under the enterprise filter); also run it with a revoked key and confirm the actionable error. Record commands and outputs in the report; drop the database and stop servers.
- [ ] **Step 5: Full verification and commit.** `pnpm lint`, `typecheck`, `test`, `build`, `pnpm test:e2e`; `uv run pytest` worker + agent, `uv run ruff check .`, `docker compose ... config --quiet`. Commit `feature: add the SDK download to enterprise settings`. Draft `.superpowers/sdd/<plan>/pr3-description.md` (what, why, shared interfaces: `RunCreate.model`, `LiveClient` signature, new route, new env var, new make target, contract regeneration; checks run; limitations stated plainly; no attribution footer).

## Self-review

- Spec coverage: SDK key via argument/env/bearer and clear 401/403 error (T1), `model` label additive and omitted when unset (T1), reproducible versioned wheel with SHA-256 shown and served from an authenticated route (T2, T3), install and first-run steps and key link (T3), real run through the downloaded wheel appearing only under its enterprise (T3 step 4). TypeScript SDK stays out of scope (only the generated `live.ts` types change).
- Gaps by design: no per-download audit event (the worker audit has no such action; recorded as a follow-up); wheel hosting for production is "build at release time and mount `AGENTWATCH_SDK_DIR`" (no web image exists in the repo yet).
