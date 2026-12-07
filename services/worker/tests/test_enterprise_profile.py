"""The enterprise profile: what an admin declares, how it is stored, and what it is never allowed to be.

Every account and token is generated at runtime. The profile is declared, not measured, so these
tests check the declared totals, the size limits, the refusal of unknown fields, atomic creation
and the refusal of a stale edit.
"""

import copy
import secrets
from uuid import uuid4

import pytest
from agentwatch_worker.enterprise_profile import (
    MAX_CLUSTERS,
    EnterpriseProfile,
    profile_totals,
)
from agentwatch_worker.live_limits import (
    ENTERPRISE_PROFILE_MAX_BODY_BYTES,
    IDENTITY_MAX_BODY_BYTES,
    body_cap,
)
from test_identity_api import ENTERPRISES, Flow, onboard_member
from test_tenancy_live import bearer


def cluster(**overrides):
    return {
        "name": "train-a",
        "node_count": 4,
        "gpus_per_node": 8,
        "gpu_model": "H100",
        "vram_gb_per_gpu": 80,
        **overrides,
    }


def profile(**sections):
    return {
        "company": {"industry": "Biotech", "tier": "pilot", "country": "US"},
        "people": {"primary_admin": {"name": "Ada Admin", "email": "ada@acme.test"}},
        "infrastructure": {
            "deployment_model": "hybrid",
            "regions": ["us-central1"],
            "clusters": [cluster(), cluster(name="infer-b", node_count=2, gpus_per_node=4)],
        },
        "workloads": {"kinds": ["training", "inference"], "expected_runs_per_day": 200},
        "limits": {"max_active_keys": 10, "data_retention_days": 90},
        **sections,
    }


@pytest.fixture
def admin(tenants):
    """The platform admin's bearer header."""
    return bearer(tenants.admin_token)


def create(client, admin, slug, body_profile=None):
    body = {"name": f"Co {slug}", "slug": slug}
    if body_profile is not None:
        body["profile"] = body_profile
    return client.post(ENTERPRISES, json=body, headers=admin)


def test_totals_count_nodes_times_gpus_and_leave_vram_null_when_a_gpu_cluster_omits_it():
    full = EnterpriseProfile.model_validate(profile())
    totals = profile_totals(full)
    assert (totals.clusters, totals.nodes, totals.gpus) == (2, 6, 40)
    assert totals.vram_gb == 4 * 8 * 80 + 2 * 4 * 80
    partial = copy.deepcopy(profile())
    del partial["infrastructure"]["clusters"][1]["vram_gb_per_gpu"]
    assert profile_totals(EnterpriseProfile.model_validate(partial)).vram_gb is None
    cpu_only = profile(
        infrastructure={
            "clusters": [cluster(name="cpu", gpus_per_node=0, gpu_model=None, vram_gb_per_gpu=None)]
        }
    )
    cpu_totals = profile_totals(EnterpriseProfile.model_validate(cpu_only))
    assert (cpu_totals.gpus, cpu_totals.vram_gb) == (0, 0)


@pytest.mark.parametrize(
    "bad",
    [
        {"company": {"surprise": 1}},
        {"infrastructure": {"clusters": [cluster(node_count=-1)]}},
        {"infrastructure": {"clusters": [cluster(gpus_per_node=65)]}},
        {"infrastructure": {"clusters": [cluster() for _ in range(MAX_CLUSTERS + 1)]}},
        {"company": {"website": "ftp://example.test"}},
        {"company": {"country": "usa"}},
        {"people": {"primary_admin": {"name": "A", "email": "not-an-email"}}},
        {"limits": {"data_retention_days": 0}},
        {"workloads": {"kinds": ["mining"]}},
        {"company": {"industry": "bad\u0000text"}},
    ],
)
def test_a_profile_outside_the_rules_is_refused(auth_client, admin, bad):
    response = create(auth_client, admin, f"bad-{secrets.token_hex(3)}", {**profile(), **bad})
    assert response.status_code == 422


def test_a_non_finite_number_is_refused_by_the_model():
    from pydantic import ValidationError

    for value in (float("inf"), float("nan")):
        with pytest.raises(ValidationError):
            EnterpriseProfile.model_validate(
                profile(infrastructure={"clusters": [cluster(vram_gb_per_gpu=value)]})
            )


def test_an_enterprise_is_created_with_its_profile_and_the_list_shows_declared_totals(
    auth_client, admin
):
    slug = f"decl-{secrets.token_hex(3)}"
    created = create(auth_client, admin, slug, profile())
    assert created.status_code == 201
    enterprise_id = created.json()["enterprise_id"]
    read = auth_client.get(f"{ENTERPRISES}/{enterprise_id}/profile", headers=admin)
    assert read.status_code == 200
    assert read.headers["cache-control"] == "no-store"
    body = read.json()
    assert body["totals"]["gpus"] == 40
    assert body["profile"]["company"]["industry"] == "Biotech"
    assert body["updated_at"] is not None
    listed = {
        row["enterprise_id"]: row
        for row in auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]
    }[enterprise_id]
    assert (listed["declared_gpu_count"], listed["declared_node_count"]) == (40, 6)


def test_an_enterprise_without_a_profile_reads_null_and_lists_no_declared_totals(
    auth_client, admin
):
    enterprise_id = create(auth_client, admin, f"none-{secrets.token_hex(3)}").json()[
        "enterprise_id"
    ]
    body = auth_client.get(f"{ENTERPRISES}/{enterprise_id}/profile", headers=admin).json()
    assert (body["profile"], body["totals"], body["updated_at"]) == (None, None, None)
    row = {
        r["enterprise_id"]: r
        for r in auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]
    }[enterprise_id]
    assert (row["declared_gpu_count"], row["declared_node_count"]) == (None, None)


def test_a_profile_with_no_cluster_lists_null_not_zero(auth_client, admin):
    enterprise_id = create(
        auth_client, admin, f"noclu-{secrets.token_hex(3)}", {"company": {"tier": "pilot"}}
    ).json()["enterprise_id"]
    row = {
        r["enterprise_id"]: r
        for r in auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]
    }[enterprise_id]
    assert row["declared_gpu_count"] is None


def test_a_profile_is_replaced_only_by_a_caller_that_read_the_current_one(auth_client, admin):
    enterprise_id = create(auth_client, admin, f"cas-{secrets.token_hex(3)}").json()[
        "enterprise_id"
    ]
    url = f"{ENTERPRISES}/{enterprise_id}/profile"
    first = auth_client.put(
        url, json={"profile": profile(), "expected_updated_at": None}, headers=admin
    )
    assert first.status_code == 200
    stamp = first.json()["updated_at"]
    # Creating again, as if nothing had been read, is refused.
    again = auth_client.put(
        url, json={"profile": profile(), "expected_updated_at": None}, headers=admin
    )
    assert again.status_code == 409
    changed = copy.deepcopy(profile())
    changed["limits"]["data_retention_days"] = 30
    second = auth_client.put(
        url, json={"profile": changed, "expected_updated_at": stamp}, headers=admin
    )
    assert second.status_code == 200
    assert second.json()["profile"]["limits"]["data_retention_days"] == 30
    # The first reader's stamp is now stale.
    stale = auth_client.put(
        url, json={"profile": profile(), "expected_updated_at": stamp}, headers=admin
    )
    assert stale.status_code == 409
    assert (
        auth_client.get(url, headers=admin).json()["profile"]["limits"]["data_retention_days"] == 30
    )


def test_a_profile_that_cannot_be_stored_creates_no_enterprise(auth_client, admin, monkeypatch):
    slug = f"atomic-{secrets.token_hex(3)}"
    store = auth_client.app.state.identity

    def fail(*args, **kwargs):
        raise RuntimeError("profile storage failed")

    original = store.store.connect

    class Failing:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *args, **kwargs):
            if "INSERT INTO enterprise_profiles" in sql:
                fail()
            return self.conn.execute(sql, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.conn, name)

    class Wrapped:
        def __enter__(self):
            self.inner = original()
            return Failing(self.inner.__enter__())

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(store.store, "connect", lambda: Wrapped())
    with pytest.raises(RuntimeError):
        create(auth_client, admin, slug, profile())
    monkeypatch.undo()
    slugs = [r["slug"] for r in auth_client.get(ENTERPRISES, headers=admin).json()["enterprises"]]
    assert slug not in slugs


def test_an_unknown_enterprise_has_no_profile_to_read_or_write(auth_client, admin):
    url = f"{ENTERPRISES}/{uuid4()}/profile"
    assert auth_client.get(url, headers=admin).status_code == 404
    assert (
        auth_client.put(
            url, json={"profile": profile(), "expected_updated_at": None}, headers=admin
        ).status_code
        == 404
    )


def test_only_a_platform_admin_may_read_or_write_a_profile(auth_client, admin, tenants):
    enterprise_id = create(auth_client, admin, f"auth-{secrets.token_hex(3)}", profile()).json()[
        "enterprise_id"
    ]
    url = f"{ENTERPRISES}/{enterprise_id}/profile"
    assert auth_client.get(url).status_code == 401
    accepted = onboard_member(Flow(auth_client), tenants, enterprise_id)[2]
    member = bearer(accepted["session_token"])
    assert auth_client.get(url, headers=member).status_code == 403
    assert (
        auth_client.put(
            url, json={"profile": profile(), "expected_updated_at": None}, headers=member
        ).status_code
        == 403
    )


def test_the_audit_log_names_the_changed_sections_and_never_their_contents(auth_client, admin):
    enterprise_id = create(auth_client, admin, f"audit-{secrets.token_hex(3)}").json()[
        "enterprise_id"
    ]
    url = f"{ENTERPRISES}/{enterprise_id}/profile"
    first = auth_client.put(
        url, json={"profile": profile(), "expected_updated_at": None}, headers=admin
    ).json()
    changed = copy.deepcopy(profile())
    changed["limits"]["data_retention_days"] = 7
    auth_client.put(
        url, json={"profile": changed, "expected_updated_at": first["updated_at"]}, headers=admin
    )
    events = auth_client.get("/v1/admin/audit?limit=100", headers=admin).json()["events"]
    ours = [e for e in events if e["enterprise_id"] == enterprise_id and "profile" in e["action"]]
    assert {e["action"] for e in ours} == {
        "enterprise.profile_created",
        "enterprise.profile_updated",
    }
    updated = next(e for e in ours if e["action"] == "enterprise.profile_updated")
    assert updated["detail"] == {"sections": ["limits"]}
    assert "ada@acme.test" not in str(ours)


def test_the_profile_routes_take_a_larger_body_than_other_identity_routes():
    assert body_cap(ENTERPRISES) == (ENTERPRISE_PROFILE_MAX_BODY_BYTES, "Request")
    assert body_cap(f"{ENTERPRISES}/{uuid4()}/profile") == (
        ENTERPRISE_PROFILE_MAX_BODY_BYTES,
        "Request",
    )
    assert body_cap(f"{ENTERPRISES}/{uuid4()}/keys") == (IDENTITY_MAX_BODY_BYTES, "Request")
    assert body_cap(f"{ENTERPRISES}/{uuid4()}") == (IDENTITY_MAX_BODY_BYTES, "Request")
    full = EnterpriseProfile.model_validate(
        profile(
            infrastructure={
                "providers": ["provider-" + "x" * 30] * 8,
                "regions": ["region-" + "x" * 30] * 20,
                "clusters": [
                    cluster(
                        name="n" * 80,
                        site="s" * 80,
                        gpu_model="g" * 80,
                        cpu_cores_per_node=128,
                        ram_gb_per_node=2048,
                        interconnect="nvlink",
                        storage_tb=500,
                    )
                ]
                * MAX_CLUSTERS,
            }
        )
    )
    assert len(full.model_dump_json()) < ENTERPRISE_PROFILE_MAX_BODY_BYTES
