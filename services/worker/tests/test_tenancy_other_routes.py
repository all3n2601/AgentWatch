"""Policy, attribution and legacy run routes are restricted by principal.

Every run, step and policy here is a synthetic test fixture, never recorded-run evidence.
"""

import asyncio
from copy import deepcopy
from uuid import UUID, uuid4

import pytest
from agentwatch_sdk.policy import RUNNER_SERVICE_ID
from agentwatch_worker import attribution_api
from agentwatch_worker.attribution_store import AttributionStore
from agentwatch_worker.auth import Scope
from agentwatch_worker.live_limits import (
    LEGACY_MAX_BODY_BYTES,
    MAX_BODY_BYTES,
    LiveBodyLimit,
    body_cap,
)
from agentwatch_worker.live_store import LiveStore, MissingRunError
from agentwatch_worker.policy_store import PolicyStore
from test_live_api import event
from test_tenancy_live import bearer, new_run

RUNS = "/v1/live/runs"
POLICY = "/v1/policies/concurrency/coding-agent"
MODEL_STATUS = "/v1/live/attribution/model"
LEGACY_ARTIFACT = "results.json"

# Documentation and health routes stay public; FastAPI's schema is not secret. Exemptions are
# (method, path) pairs so a new method on a public path is not exempt by accident.
PUBLIC_ROUTES = {
    ("GET", "/healthz"),
    ("GET", "/readyz"),
    ("GET", "/docs"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
    ("GET", "/docs/oauth2-redirect"),
}
# Routes that must be reachable without credentials because they establish them (login,
# accepting an invite or a reset token). Everything else under /v1/auth, /v1/admin and
# /v1/enterprise is guarded.
OPEN_IDENTITY_ROUTES: set[tuple[str, str]] = {
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/accept-invite"),
    ("POST", "/v1/auth/reset-password"),
}
# A credential with a valid shape that no principal owns.
UNKNOWN_KEY = "aw_live_" + "0" * 40


def policy_change(expected_version: int = 0) -> dict:
    return {
        "request_id": str(uuid4()),
        "expected_version": expected_version,
        "action": "set",
        "limits": {"test_jobs": 2},
        "operator": "fixture-operator",
        "reason": "fixture policy change",
    }


def registration_of(base: dict, service_id: str = RUNNER_SERVICE_ID) -> dict:
    resource = base["resources"][0] | {"service_id": service_id}
    return base | {"request_id": str(uuid4()), "resources": [resource]}


def close_step(client, token: str, run_id: str, step_id: str = "tool-1") -> None:
    records = [
        event(run_id, 0, "queued", step_id=step_id, service_id=RUNNER_SERVICE_ID),
        event(run_id, 1, "running", step_id=step_id, service_id=RUNNER_SERVICE_ID),
        event(run_id, 2, "completed", step_id=step_id, service_id=RUNNER_SERVICE_ID),
    ]
    response = client.post(
        f"{RUNS}/{run_id}/records", json={"records": records}, headers=bearer(token)
    )
    assert response.status_code == 200, response.text


def platform_tokens(tenants) -> list[str]:
    return [tenants.admin_token, tenants.service_token]


def enterprise_tokens(tenants) -> list[str]:
    return [
        tenants.first.member_token,
        tenants.first.key_token,
        tenants.second.member_token,
        tenants.second.key_token,
    ]


# Policy and model status: project level.


@pytest.mark.parametrize("path", [f"{POLICY}/versions", MODEL_STATUS])
def test_enterprise_principals_cannot_read_policy_history_or_model_status(
    auth_client, tenants, path
):
    for token in enterprise_tokens(tenants):
        assert auth_client.get(path, headers=bearer(token)).status_code == 403
    for token in platform_tokens(tenants):
        assert auth_client.get(path, headers=bearer(token)).status_code == 200


def test_sdk_keys_read_the_active_policy_without_operator_detail(auth_client, tenants):
    # An agent runner reads the policy before it starts, and may hold an enterprise key.
    auth_client.post(
        f"{POLICY}/versions", json=policy_change(0), headers=bearer(tenants.admin_token)
    )
    for tenant in (tenants.first, tenants.second):
        seen = auth_client.get(POLICY, headers=bearer(tenant.key_token))
        assert seen.status_code == 200
        body = seen.json()
        assert body["version"] == 1 and body["limits"]
        assert (body["operator"], body["reason"], body["request_id"]) == (None, None, None)
        # Members have no use for it, and are still refused.
        assert auth_client.get(POLICY, headers=bearer(tenant.member_token)).status_code == 403
    for token in platform_tokens(tenants):
        full = auth_client.get(POLICY, headers=bearer(token)).json()
        assert full["reason"] == "fixture policy change"


def test_enterprise_principals_cannot_change_policy(auth_client, tenants):
    for token in enterprise_tokens(tenants):
        response = auth_client.post(
            f"{POLICY}/versions", json=policy_change(), headers=bearer(token)
        )
        assert response.status_code == 403
    # Nothing was written by the refused calls.
    active = auth_client.get(POLICY, headers=bearer(tenants.admin_token)).json()
    assert active["version"] == 0


def test_platform_principals_can_change_policy(auth_client, tenants):
    admin = auth_client.post(
        f"{POLICY}/versions", json=policy_change(0), headers=bearer(tenants.admin_token)
    )
    service = auth_client.post(
        f"{POLICY}/versions", json=policy_change(1), headers=bearer(tenants.service_token)
    )
    assert admin.status_code == 201
    assert service.status_code == 201


def test_policy_routes_authenticate_before_validating_the_body(auth_client, tenants):
    assert auth_client.post(f"{POLICY}/versions", json={}).status_code == 401
    refused = auth_client.post(
        f"{POLICY}/versions", json={}, headers=bearer(tenants.first.member_token)
    )
    assert refused.status_code == 403


# Policy link and attributions of one run.


def test_member_and_key_see_the_policy_link_and_attributions_of_their_own_run(
    auth_client, tenants, registration
):
    owner = tenants.first
    run_id = new_run(auth_client, owner.key_token, registration_of(registration))
    close_step(auth_client, owner.key_token, run_id)

    for token in (owner.member_token, owner.key_token):
        policy = auth_client.get(f"{RUNS}/{run_id}/policy", headers=bearer(token))
        assert policy.status_code == 200
        assert policy.json()["run_id"] == run_id
        assert policy.json()["applicable"] is True
        assert [v["version"] for v in policy.json()["versions"]] == [0]

        attributions = auth_client.get(f"{RUNS}/{run_id}/attributions", headers=bearer(token))
        assert attributions.status_code == 200
        page = attributions.json()
        assert page["run_id"] == run_id
        assert [a["record"]["step_id"] for a in page["attributions"]] == ["tool-1"]
        assert page["model"]["state"]


@pytest.mark.parametrize("suffix", ["policy", "attributions"])
def test_another_enterprises_run_is_byte_identical_to_a_missing_run(
    auth_client, tenants, registration, suffix
):
    run_id = new_run(auth_client, tenants.first.member_token, registration_of(registration))
    close_step(auth_client, tenants.first.member_token, run_id)

    for token in (tenants.second.member_token, tenants.second.key_token):
        foreign = auth_client.get(f"{RUNS}/{run_id}/{suffix}", headers=bearer(token))
        absent = auth_client.get(f"{RUNS}/{uuid4()}/{suffix}", headers=bearer(token))
        assert absent.status_code == 404
        assert foreign.status_code == absent.status_code
        assert foreign.content == absent.content
    # The foreign poll did no attribution work for the owner's run.
    owner = auth_client.get(
        f"{RUNS}/{run_id}/attributions", headers=bearer(tenants.first.member_token)
    )
    assert owner.status_code == 200


@pytest.mark.parametrize("suffix", ["policy", "attributions"])
def test_platform_principals_read_any_run_and_the_filter_narrows(
    auth_client, tenants, registration, suffix
):
    run_id = new_run(auth_client, tenants.first.member_token, registration_of(registration))
    wrong = {"enterprise": str(tenants.second.enterprise_id)}
    right = {"enterprise": str(tenants.first.enterprise_id)}

    for token in platform_tokens(tenants):
        assert (
            auth_client.get(f"{RUNS}/{run_id}/{suffix}", headers=bearer(token)).status_code == 200
        )
    admin = bearer(tenants.admin_token)
    assert (
        auth_client.get(f"{RUNS}/{run_id}/{suffix}", params=right, headers=admin).status_code == 200
    )
    assert (
        auth_client.get(f"{RUNS}/{run_id}/{suffix}", params=wrong, headers=admin).status_code == 404
    )
    malformed = auth_client.get(
        f"{RUNS}/{run_id}/{suffix}", params={"enterprise": "nope"}, headers=admin
    )
    assert malformed.status_code == 422


def test_member_cannot_widen_the_policy_scope_with_the_enterprise_filter(
    auth_client, tenants, registration
):
    run_id = new_run(auth_client, tenants.second.member_token, registration_of(registration))
    response = auth_client.get(
        f"{RUNS}/{run_id}/policy",
        params={"enterprise": str(tenants.second.enterprise_id)},
        headers=bearer(tenants.first.member_token),
    )
    assert response.status_code == 404


OPERATOR_DETAIL = ("operator", "reason", "request_id")


def test_run_policy_withholds_platform_operator_detail_from_enterprises(
    auth_client, tenants, registration
):
    runs = {
        tenant: new_run(auth_client, tenant.member_token, registration_of(registration))
        for tenant in (tenants.first, tenants.second)
    }
    change = policy_change(0) | {
        "operator": "ops-" + uuid4().hex[:8],
        "reason": "secret operator note " + uuid4().hex,
    }
    created = auth_client.post(
        f"{POLICY}/versions", json=change, headers=bearer(tenants.admin_token)
    )
    assert created.status_code == 201, created.text
    hidden = [change["operator"], change["reason"], change["request_id"]]

    for tenant, run_id in runs.items():
        for token in (tenant.member_token, tenant.key_token):
            response = auth_client.get(f"{RUNS}/{run_id}/policy", headers=bearer(token))
            assert response.status_code == 200
            assert not [value for value in hidden if value in response.text]
            versions = response.json()["versions"]
            # What was configured, and when, stays visible; who changed it and why does not.
            assert [(v["version"], v["action"]) for v in versions] == [(0, "baseline"), (1, "set")]
            assert versions[1]["limits"] == {"test_jobs": 2}
            assert versions[1]["created_at"] is not None
            assert versions[1]["enforcement_scope"] == "runner_process"
            assert [v[field] for v in versions for field in OPERATOR_DETAIL] == [None] * 6

    for token in platform_tokens(tenants):
        response = auth_client.get(f"{RUNS}/{runs[tenants.first]}/policy", headers=bearer(token))
        assert response.status_code == 200
        latest = response.json()["versions"][1]
        assert [latest[field] for field in OPERATOR_DETAIL] == hidden


# Stores directly.


def test_stores_report_a_foreign_run_like_a_random_run(auth_client, tenants, registration):
    run_id = UUID(new_run(auth_client, tenants.first.member_token, registration_of(registration)))
    foreign = Scope("enterprise", tenants.second.enterprise_id)
    own = Scope("enterprise", tenants.first.enterprise_id)
    store = auth_client.app.state.store
    policies = PolicyStore(store)
    attribution = auth_client.app.state.attribution
    assert isinstance(attribution, AttributionStore)

    live = LiveStore(store)

    def messages(target: UUID, scope: Scope) -> list[str]:
        calls = (
            lambda: policies.run_policy(target, scope),
            lambda: attribution.page(target, 0, 10, scope),
            lambda: live.require_in_scope(target, scope),
        )
        found = []
        for call in calls:
            with pytest.raises(MissingRunError) as raised:
                call()
            found.append(str(raised.value))
        return found

    for scope in (foreign, Scope("unassigned")):
        assert messages(run_id, scope) == messages(uuid4(), scope)
    assert policies.run_policy(run_id, own)["run_id"] == str(run_id)
    assert attribution.page(run_id, 0, 10, Scope("all"))["run_id"] == str(run_id)


# Legacy runs.


def test_legacy_runs_are_platform_only(auth_client, tenants, evidence):
    run_id = evidence["result"]["run_id"]
    telemetry = {"spans": evidence["spans"]}
    created = auth_client.post("/v1/runs", json=evidence, headers=bearer(tenants.admin_token))
    assert created.status_code == 201, created.text

    def calls(token: str):
        headers = bearer(token)
        return {
            "ingest": auth_client.post("/v1/runs", json=evidence, headers=headers),
            "list": auth_client.get("/v1/runs", headers=headers),
            "get": auth_client.get(f"/v1/runs/{run_id}", headers=headers),
            "telemetry": auth_client.post(
                f"/v1/runs/{run_id}/telemetry", json=telemetry, headers=headers
            ),
            "artifact": auth_client.get(
                f"/v1/runs/{run_id}/artifacts/{LEGACY_ARTIFACT}", headers=headers
            ),
        }

    for token in enterprise_tokens(tenants):
        assert {name: r.status_code for name, r in calls(token).items()} == dict.fromkeys(
            ("ingest", "list", "get", "telemetry", "artifact"), 403
        )
    for token in platform_tokens(tenants):
        results = calls(token)
        assert results["ingest"].status_code == 200
        assert results["list"].status_code == 200
        assert results["get"].status_code == 200
        assert results["telemetry"].status_code == 200
        assert results["artifact"].status_code == 200
        assert run_id in {run["run_id"] for run in results["list"].json()["runs"]}


# Route inventory.


def flatten_routes(routes) -> list:
    """Every concrete route, descending into routers included with `include_router`.

    FastAPI wraps an included router in an object that exposes its routes, with prefixes
    applied, through `effective_candidates()`. An entry that is neither a route nor such a
    wrapper fails the test instead of being skipped, so a new kind of route cannot hide here.
    """
    flat = []
    for route in routes:
        if hasattr(route, "effective_candidates"):
            flat.extend(flatten_routes(route.effective_candidates()))
        elif hasattr(route, "path") and hasattr(route, "methods"):
            flat.append(route)
        else:
            raise AssertionError(f"Unrecognized route entry: {route!r}")
    return flat


def concrete_path(route) -> str:
    path = route.path
    for name in route.param_convertors:
        value = LEGACY_ARTIFACT if name == "filename" else str(uuid4())
        path = path.replace("{" + name + "}", value)
    return path


def guarded_routes(app) -> list[tuple[str, object]]:
    """Every (method, route) that is not an explicit public or identity-establishing route."""
    exempt = PUBLIC_ROUTES | OPEN_IDENTITY_ROUTES
    routes = flatten_routes(app.routes)
    assert routes, "route inventory is empty"
    return [
        (method, route)
        for route in routes
        for method in sorted(route.methods - {"HEAD", "OPTIONS"})
        if (method, route.path) not in exempt
    ]


# Ordering contract. FastAPI reads and decodes a JSON body before it resolves dependencies, so a
# body that is not parseable JSON can answer 422 before authentication runs; nothing is
# disclosed by that. A schema-invalid or valid body is validated only after the route's
# authentication dependency, so it answers 401 without credentials. The size bound
# (`LiveBodyLimit`) runs before both and answers 413 for an oversized body.
def test_every_route_requires_authentication_in_required_mode(auth_client):
    checked = 0
    for method, route in guarded_routes(auth_client.app):
        path = concrete_path(route)
        for headers in ({}, bearer(UNKNOWN_KEY)):
            response = auth_client.request(method, path, json={}, headers=headers)
            assert response.status_code == 401, (
                f"{method} {route.path} answered {response.status_code} without valid credentials"
            )
        checked += 1
    # 6 live run + 3 policy + 2 attribution + 5 legacy + 13 identity routes at the time of
    # writing; a silently empty inventory must not pass.
    assert checked >= 29


def test_malformed_json_is_never_accepted_without_credentials(auth_client):
    posts = [(m, r) for m, r in guarded_routes(auth_client.app) if m == "POST"]
    assert len(posts) >= 6
    for method, route in posts:
        for headers in ({}, bearer(UNKNOWN_KEY)):
            response = auth_client.request(
                method,
                concrete_path(route),
                content=b"{not json",
                headers=headers | {"Content-Type": "application/json"},
            )
            # 422 is FastAPI decoding the body before the dependency; see the contract above.
            assert response.status_code in (401, 422), (
                f"{method} {route.path} answered {response.status_code} to malformed JSON"
            )


def test_legacy_run_bodies_are_size_bounded_before_authentication(auth_client, tenants, evidence):
    oversized = b" " * (LEGACY_MAX_BODY_BYTES + 1)
    for path in ("/v1/runs", f"/v1/runs/{uuid4()}/telemetry"):
        for headers in ({}, bearer(tenants.admin_token), bearer(tenants.first.member_token)):
            response = auth_client.post(
                path, content=oversized, headers=headers | {"Content-Type": "application/json"}
            )
            assert response.status_code == 413, path
            assert response.json() == {"detail": f"Request exceeds {LEGACY_MAX_BODY_BYTES} bytes"}
    # A normal run is still accepted for the platform principals.
    for token in platform_tokens(tenants):
        copy = deepcopy(evidence)
        run_id = str(uuid4())
        copy["result"]["run_id"] = run_id
        copy["spans"][0]["attributes"]["agentwatch.run_id"] = run_id
        created = auth_client.post("/v1/runs", json=copy, headers=bearer(token))
        assert created.status_code == 201, created.text


def test_legacy_body_limit_rejects_on_content_length_without_reading_the_body():
    reads = []
    sent = []

    async def downstream(scope, receive, send):
        raise AssertionError("An oversized request must not reach the application")

    async def receive():
        reads.append(True)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/runs",
        "headers": [(b"content-length", str(LEGACY_MAX_BODY_BYTES + 1).encode())],
    }
    asyncio.run(LiveBodyLimit(downstream)(scope, receive, send))

    assert reads == []
    assert sent[0]["status"] == 413


@pytest.mark.parametrize("path", ["/v1/runs", f"/v1/runs/{uuid4()}/telemetry"])
def test_legacy_body_limit_rejects_a_chunked_body_without_content_length(path):
    # Three chunks: the second crosses the cap, so the third must never be requested.
    chunk = b" " * (LEGACY_MAX_BODY_BYTES // 2 + 1)
    chunks = [
        {"type": "http.request", "body": chunk, "more_body": True},
        {"type": "http.request", "body": chunk, "more_body": True},
        {"type": "http.request", "body": b"]", "more_body": False},
    ]
    sent = []

    async def downstream(scope, receive, send):
        raise AssertionError("An oversized request must not reach the application")

    async def receive():
        return chunks.pop(0)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": path, "headers": []}
    asyncio.run(LiveBodyLimit(downstream)(scope, receive, send))

    assert len(chunks) == 1
    assert sent[0]["status"] == 413
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert body == f'{{"detail":"Request exceeds {LEGACY_MAX_BODY_BYTES} bytes"}}'.encode()


def test_body_limit_leaves_other_paths_and_methods_alone():
    assert body_cap("/v1/runs")[0] == LEGACY_MAX_BODY_BYTES
    assert body_cap(f"/v1/runs/{uuid4()}/telemetry")[0] == LEGACY_MAX_BODY_BYTES
    assert body_cap("/v1/live/runs")[0] == MAX_BODY_BYTES
    assert body_cap("/v1/policies/concurrency/coding-agent/versions")[0] == MAX_BODY_BYTES
    assert body_cap("/v1/runsX") is None
    assert body_cap("/healthz") is None


# A foreign poll must not trigger attribution work on someone else's run.


def test_foreign_attribution_poll_does_no_attribution_work(
    auth_client, tenants, registration, monkeypatch
):
    run_id = new_run(auth_client, tenants.first.member_token, registration_of(registration))
    close_step(auth_client, tenants.first.member_token, run_id)
    # The pass after the ingest already attributed the step; drop its row so work is pending.
    with auth_client.app.state.store.connect() as conn:
        conn.execute("DELETE FROM live_step_attributions WHERE run_id=%s", (run_id,))
    attribution = auth_client.app.state.attribution
    calls: list[str] = []
    real_work = attribution.has_attribution_work

    def spy_work(target):
        calls.append("has_attribution_work")
        return real_work(target)

    def spy_attribute(store, target):
        calls.append("attribute_run_logged")

    monkeypatch.setattr(attribution, "has_attribution_work", spy_work)
    monkeypatch.setattr(attribution_api, "attribute_run_logged", spy_attribute)
    url = f"{RUNS}/{run_id}/attributions"

    for token in (tenants.second.member_token, tenants.second.key_token):
        assert auth_client.get(url, headers=bearer(token)).status_code == 404
    assert calls == []

    assert auth_client.get(url, headers=bearer(tenants.first.member_token)).status_code == 200
    assert calls == ["has_attribution_work", "attribute_run_logged"]
