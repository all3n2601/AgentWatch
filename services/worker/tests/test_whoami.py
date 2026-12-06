"""`GET /v1/live/whoami` reports the identity the worker resolves for the presented credential."""

from agentwatch_worker.identity_store import IdentityStore

WHOAMI = "/v1/live/whoami"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_key_reports_its_enterprise_and_key(auth_client, tenants):
    tenant = tenants.first

    response = auth_client.get(WHOAMI, headers=bearer(tenant.key_token))

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "sdk_key"
    assert body["enterprise"] == {
        "enterprise_id": str(tenant.enterprise_id),
        "name": "Acme",
        "status": "active",
    }
    assert body["key"]["key_id"] == str(tenant.key_id)
    assert body["key"]["name"] == "acme sdk"
    assert body["key"]["visible_prefix"]
    assert tenant.key_token.startswith(body["key"]["visible_prefix"])
    assert body["key"]["visible_prefix"] != tenant.key_token


def test_key_of_the_second_enterprise_reports_that_enterprise(auth_client, tenants):
    body = auth_client.get(WHOAMI, headers=bearer(tenants.second.key_token)).json()

    assert body["enterprise"]["enterprise_id"] == str(tenants.second.enterprise_id)
    assert body["key"]["key_id"] == str(tenants.second.key_id)


def test_member_session_reports_enterprise_without_key(auth_client, tenants):
    response = auth_client.get(WHOAMI, headers=bearer(tenants.first.member_token))

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "member"
    assert body["enterprise"]["enterprise_id"] == str(tenants.first.enterprise_id)
    assert body["key"] is None


def test_platform_admin_session_has_no_enterprise_or_key(auth_client, tenants):
    response = auth_client.get(WHOAMI, headers=bearer(tenants.admin_token))

    assert response.status_code == 200
    assert response.json() == {"kind": "platform_admin", "enterprise": None, "key": None}


def test_service_token_reports_platform_service_without_enterprise(auth_client, tenants):
    response = auth_client.get(WHOAMI, headers=bearer(tenants.service_token))

    assert response.status_code == 200
    assert response.json() == {"kind": "platform_service", "enterprise": None, "key": None}


def test_revoked_key_is_401(auth_client, tenants):
    tenant = tenants.first
    assert auth_client.get(WHOAMI, headers=bearer(tenant.key_token)).status_code == 200
    tenants.identity.revoke_key(tenants.admin_id, tenant.key_id, tenant.enterprise_id)

    assert auth_client.get(WHOAMI, headers=bearer(tenant.key_token)).status_code == 401


def test_suspended_enterprise_key_is_403(auth_client, tenants):
    tenant = tenants.first
    tenants.identity.set_enterprise_status(tenants.admin_id, tenant.enterprise_id, "suspended")

    assert auth_client.get(WHOAMI, headers=bearer(tenant.key_token)).status_code == 403
    assert auth_client.get(WHOAMI, headers=bearer(tenants.second.key_token)).status_code == 200


def test_key_whose_record_vanishes_after_authentication_is_401(auth_client, tenants, monkeypatch):
    # Authentication resolves the key without describe_key, so patching it only reaches
    # the whoami lookup that races with a deletion.
    monkeypatch.setattr(IdentityStore, "describe_key", lambda self, key_id: None)
    token = tenants.first.key_token

    response = auth_client.get(WHOAMI, headers=bearer(token))

    assert response.status_code == 401
    assert token not in response.text
    assert "enterprise" not in response.text


def test_member_whose_record_vanishes_after_authentication_is_401(
    auth_client, tenants, monkeypatch
):
    monkeypatch.setattr(IdentityStore, "describe_user", lambda self, user_id: None)
    token = tenants.first.member_token

    response = auth_client.get(WHOAMI, headers=bearer(token))

    assert response.status_code == 401
    assert token not in response.text
    assert "enterprise" not in response.text


def test_missing_credential_is_401_in_required_mode(auth_client, tenants):
    assert auth_client.get(WHOAMI).status_code == 401


def test_open_mode_without_credential_is_platform_service(client):
    response = client.get(WHOAMI)

    assert response.status_code == 200
    assert response.json() == {"kind": "platform_service", "enterprise": None, "key": None}


def test_open_mode_unknown_key_is_401(client):
    response = client.get(WHOAMI, headers=bearer("aw_live_not-a-real-key"))

    assert response.status_code == 401


def test_response_has_no_secret_material(auth_client, tenants):
    token = tenants.first.key_token

    response = auth_client.get(WHOAMI, headers=bearer(token))

    assert response.status_code == 200
    assert token not in response.text
    assert "token" not in response.text
    assert "key_hash" not in response.text
    assert response.headers["Cache-Control"] == "no-store"
