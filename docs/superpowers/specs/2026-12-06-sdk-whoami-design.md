# SDK "who am I" design

Approved 2026-12-06 (short design, small change).

## Intent

An SDK user cannot tell which enterprise a key records into. A wrong key shows up only as a
`404` on a run, or as runs filed under the wrong enterprise. `GET /v1/live/whoami` and
`LiveClient.whoami()` report the identity the worker resolves for the presented credential.

## Goals

- Report the resolved principal kind, its enterprise (id, name, status) and, for an SDK key, the
  key's id, name and visible prefix.
- Work for every credential the live routes accept: SDK key, platform service token, and open
  mode without a credential.

## Non-goals

- No session (browser) identity: `/v1/auth/me` keeps that job.
- No new credential type, no key management, no change to tenant scoping.

## Anti-goals

- The response never carries a token or its hash.
- A revoked key, an unknown key or a suspended enterprise is not softened: the existing `401`
  and `403` answers stay, so `whoami` cannot be used to probe past them.

## Constraints

- Tenant rules in `services/worker/src/agentwatch_worker/auth.py` stay the only place that
  resolves a credential; `whoami` reads the already-resolved `Principal`.
- API change is additive; `api/openapi/live.json`, the Python SDK, the TypeScript types and
  the docs change together.

## Approaches

1. **Chosen: `GET /v1/live/whoami` in the live router.** It uses the same caller dependency as
   the other live routes, so SDK keys work, and it lands in the OpenAPI file the SDK consumes.
2. Extend `/v1/auth/me`. Rejected: it is session-only and would mix session and key identity
   in one response shape.

## Design

- Response `WhoAmI`: `kind` (`sdk_key`, `platform_service`, `platform_admin`, `member`),
  `enterprise` (`enterprise_id`, `name`, `status`) or null, and `key` (`key_id`, `name`,
  `visible_prefix`) or null.
- The platform service token and open mode both report `kind: platform_service` with
  `enterprise: null`: runs recorded with it are unassigned.
- `LiveClient.whoami()` returns a `WhoAmI` model; `examples/record_run.py` prints it before
  recording.
- Docs: SDK README and `docs/enterprise-accounts.md`.

## Tests

Valid key; revoked key (`401`); suspended enterprise (`403`); service token; open mode; no
secret or hash in the body; SDK client round trip against the worker.

## Left to the builder

Exact Pydantic field layout and where the identity lookup for the key's name and enterprise
name lives in `identity_store.py` (reuse `resolve_key` if it can return them, else one query).
