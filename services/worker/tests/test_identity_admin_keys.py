"""The platform admin's per-enterprise SDK key listing."""

from uuid import uuid4

from test_tenancy_live import bearer


def keys_path(enterprise_id) -> str:
    return f"/v1/admin/enterprises/{enterprise_id}/keys"


def test_admin_lists_keys_of_one_enterprise(auth_client, tenants):
    extra = tenants.identity.create_key(tenants.admin_id, tenants.first.enterprise_id, "second key")
    tenants.identity.revoke_key(tenants.admin_id, tenants.first.key_id, None)

    response = auth_client.get(
        keys_path(tenants.first.enterprise_id), headers=bearer(tenants.admin_token)
    )

    assert response.status_code == 200, response.text
    keys = response.json()["keys"]
    # Only enterprise A's keys, oldest first, revoked ones included and marked.
    assert [key["key_id"] for key in keys] == [str(tenants.first.key_id), str(extra["key_id"])]
    assert {key["enterprise_id"] for key in keys} == {str(tenants.first.enterprise_id)}
    assert keys[0]["revoked_at"] is not None
    assert keys[1]["revoked_at"] is None
    assert keys[0]["visible_prefix"] == tenants.first.key_token[:12]
    # The listing never carries a secret or its hash.
    assert tenants.first.key_token not in response.text
    assert extra["token"] not in response.text
    assert tenants.second.key_token not in response.text
    for field in keys:
        assert "token" not in field
        assert "key_hash" not in field


def test_admin_key_listing_is_refused_to_members_and_unknown_enterprise_is_404(
    auth_client, tenants
):
    path = keys_path(tenants.first.enterprise_id)
    for token in (
        tenants.first.member_token,
        tenants.second.member_token,
        tenants.first.key_token,
        tenants.service_token,
    ):
        refused = auth_client.get(path, headers=bearer(token))
        assert refused.status_code == 403, refused.text
        assert refused.json() == {"detail": "Forbidden"}
    assert auth_client.get(path).status_code == 401

    unknown = auth_client.get(keys_path(uuid4()), headers=bearer(tenants.admin_token))
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Not found"}


def test_enterprise_without_keys_lists_an_empty_array(auth_client, tenants):
    empty = tenants.identity.create_enterprise(tenants.admin_id, "Empty", "empty")

    response = auth_client.get(
        keys_path(empty["enterprise_id"]), headers=bearer(tenants.admin_token)
    )

    assert response.status_code == 200
    assert response.json() == {"keys": []}
