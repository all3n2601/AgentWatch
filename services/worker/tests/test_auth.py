"""Principal resolution, tenant scope and auth mode."""

import logging
from typing import Annotated
from uuid import uuid4

import pytest
from agentwatch_worker.app import app
from agentwatch_worker.auth import (
    MAX_PRESENTED_TOKEN_LENGTH,
    AuthConfig,
    Principal,
    Scope,
    is_service_token,
    principal,
    require_admin,
    require_platform,
    require_session,
)
from fastapi import APIRouter, Depends, HTTPException

ENTERPRISE = uuid4()
OTHER_ENTERPRISE = uuid4()
MEMBER = Principal("member", uuid4(), ENTERPRISE, None)
KEY = Principal("sdk_key", None, ENTERPRISE, uuid4())
ADMIN = Principal("platform_admin", uuid4(), None, None)
SERVICE = Principal("platform_service", None, None, None)


@pytest.fixture
def who_router():
    """Mount throwaway routes on the app and restore its routes afterwards."""
    router = APIRouter()

    @router.get("/_test/who")
    def who(p: Annotated[Principal, Depends(principal)], enterprise: str | None = None):
        try:
            scope = p.read_scope(enterprise)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        return {
            "kind": p.kind,
            "enterprise_id": None if p.enterprise_id is None else str(p.enterprise_id),
            "scope": scope.kind,
        }

    @router.get("/_test/platform")
    def platform(p: Annotated[Principal, Depends(require_platform)]):
        return {"kind": p.kind}

    @router.get("/_test/admin")
    def admin(p: Annotated[Principal, Depends(require_admin)]):
        return {"kind": p.kind}

    @router.get("/_test/session")
    def session(p: Annotated[Principal, Depends(require_session)]):
        return {"kind": p.kind}

    saved = list(app.router.routes)
    app.include_router(router)
    try:
        yield
    finally:
        app.router.routes[:] = saved


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def assert_unauthenticated(response):
    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert response.headers["www-authenticate"] == "Bearer"


def assert_suspended(response):
    assert response.status_code == 403
    assert response.json() == {"detail": "Account suspended"}


def test_required_mode_rejects_missing_header(auth_client, who_router):
    assert_unauthenticated(auth_client.get("/_test/who"))


def test_open_mode_without_header_is_platform_service(client, who_router):
    response = client.get("/_test/who")

    assert response.status_code == 200
    assert response.json() == {"kind": "platform_service", "enterprise_id": None, "scope": "all"}


def test_open_mode_valid_token_still_resolves_normally(client, who_router):
    identity = client.app.state.identity
    admin = identity.create_platform_admin("root@example.com", "p" * 16)
    enterprise = identity.create_enterprise(admin["user_id"], "Acme", "acme")
    key = identity.create_key(admin["user_id"], enterprise["enterprise_id"], "sdk")

    response = client.get("/_test/who", headers=bearer(key["token"]))

    assert response.json()["kind"] == "sdk_key"
    assert response.json()["enterprise_id"] == str(enterprise["enterprise_id"])


@pytest.mark.parametrize(
    "token", ["aw_live_" + "x" * 40, "aw_sess_" + "x" * 40, "plain", "x" * 600]
)
def test_open_mode_never_downgrades_a_bad_credential(client, who_router, token):
    assert_unauthenticated(client.get("/_test/who", headers=bearer(token)))


def test_each_token_kind_resolves_to_its_principal(auth_client, tenants, who_router):
    expected = [
        (tenants.service_token, "platform_service", None, "all"),
        (tenants.admin_token, "platform_admin", None, "all"),
        (tenants.first.member_token, "member", tenants.first.enterprise_id, "enterprise"),
        (tenants.second.key_token, "sdk_key", tenants.second.enterprise_id, "enterprise"),
    ]
    for token, kind, enterprise_id, scope in expected:
        response = auth_client.get("/_test/who", headers=bearer(token))

        assert response.status_code == 200
        assert response.json() == {
            "kind": kind,
            "enterprise_id": None if enterprise_id is None else str(enterprise_id),
            "scope": scope,
        }


def test_service_token_works_in_open_mode(client, who_router):
    client.app.state.auth = AuthConfig("open", "s" * 20)

    response = client.get("/_test/who", headers=bearer("s" * 20))

    assert response.json()["kind"] == "platform_service"


def test_wrong_service_token_is_401_without_echoing_it(auth_client, tenants, who_router, caplog):
    presented = tenants.service_token + "-wrong"
    with caplog.at_level(logging.DEBUG):
        response = auth_client.get("/_test/who", headers=bearer(presented))

    assert_unauthenticated(response)
    assert presented not in response.text
    assert presented not in caplog.text


def test_unknown_prefixed_and_revoked_credentials_look_identical(auth_client, tenants, who_router):
    tenants.identity.revoke_key(tenants.admin_id, tenants.first.key_id, None)
    tenants.identity.logout(tenants.second.member_token)
    bodies = []
    for token in (
        tenants.first.key_token,
        tenants.second.member_token,
        "aw_live_" + "z" * 43,
        "aw_sess_" + "z" * 43,
        "aw_inv_" + "z" * 43,
    ):
        response = auth_client.get("/_test/who", headers=bearer(token))

        assert_unauthenticated(response)
        bodies.append(response.content)
    assert len(set(bodies)) == 1


@pytest.mark.parametrize(
    "header",
    ["Basic abc", "Bearer", "Bearer a b", "Token abc", "Bearer  ", "", "Bearer " + "x" * 513],
)
def test_malformed_authorization_header_is_401(auth_client, who_router, header):
    assert_unauthenticated(auth_client.get("/_test/who", headers={"Authorization": header}))


def test_bearer_scheme_is_case_insensitive(auth_client, tenants, who_router):
    response = auth_client.get(
        "/_test/who", headers={"Authorization": f"bEaReR {tenants.service_token}"}
    )

    assert response.json()["kind"] == "platform_service"


def test_repeated_authorization_headers_are_401(auth_client, tenants, who_router):
    response = auth_client.get(
        "/_test/who",
        headers=[
            ("Authorization", f"Bearer {tenants.service_token}"),
            ("Authorization", f"Bearer {tenants.admin_token}"),
        ],
    )

    assert_unauthenticated(response)


def test_suspended_enterprise_blocks_sessions_and_keys_with_403(auth_client, tenants, who_router):
    live = auth_client.get("/_test/who", headers=bearer(tenants.first.member_token))
    assert live.status_code == 200
    tenants.identity.set_enterprise_status(
        tenants.admin_id, tenants.first.enterprise_id, "suspended"
    )

    assert_suspended(auth_client.get("/_test/who", headers=bearer(tenants.first.member_token)))
    assert_suspended(auth_client.get("/_test/who", headers=bearer(tenants.first.key_token)))
    other = auth_client.get("/_test/who", headers=bearer(tenants.second.member_token))
    assert other.status_code == 200


def test_deactivated_user_status_is_403(auth_client, tenants, who_router, monkeypatch):
    # Deactivation revokes sessions (401); the 403 branch guards a session that still resolves.
    monkeypatch.setattr(
        auth_client.app.state.identity,
        "resolve_session",
        lambda token: {
            "user_id": tenants.first.user_id,
            "email": "member@acme.example.com",
            "role": "enterprise_member",
            "enterprise_id": tenants.first.enterprise_id,
            "user_status": "deactivated",
            "enterprise_status": "active",
        },
    )

    assert_suspended(auth_client.get("/_test/who", headers=bearer(tenants.first.member_token)))


def test_deactivated_user_session_is_401_after_revocation(auth_client, tenants, who_router):
    tenants.identity.set_user_status(tenants.admin_id, tenants.first.user_id, "deactivated")

    assert_unauthenticated(
        auth_client.get("/_test/who", headers=bearer(tenants.first.member_token))
    )


def test_enterprise_query_is_ignored_for_members_and_honoured_for_platform(
    auth_client, tenants, who_router
):
    other = str(tenants.second.enterprise_id)

    member = auth_client.get(
        f"/_test/who?enterprise={other}", headers=bearer(tenants.first.member_token)
    )
    admin = auth_client.get(f"/_test/who?enterprise={other}", headers=bearer(tenants.admin_token))
    unassigned = auth_client.get(
        "/_test/who?enterprise=unassigned", headers=bearer(tenants.admin_token)
    )
    invalid = auth_client.get("/_test/who?enterprise=nope", headers=bearer(tenants.admin_token))

    assert member.json()["scope"] == "enterprise"
    assert admin.json()["scope"] == "enterprise"
    assert unassigned.json()["scope"] == "unassigned"
    assert invalid.status_code == 400


def test_role_dependencies_return_403_for_the_wrong_kind(auth_client, tenants, who_router):
    tokens = {
        "platform_service": tenants.service_token,
        "platform_admin": tenants.admin_token,
        "member": tenants.first.member_token,
        "sdk_key": tenants.first.key_token,
    }
    allowed = {
        "/_test/platform": {"platform_service", "platform_admin"},
        "/_test/admin": {"platform_admin"},
        "/_test/session": {"member", "platform_admin"},
    }
    for path, kinds in allowed.items():
        for kind, token in tokens.items():
            response = auth_client.get(path, headers=bearer(token))

            if kind in kinds:
                assert response.status_code == 200, (path, kind)
                assert response.json() == {"kind": kind}
            else:
                assert response.status_code == 403, (path, kind)
                assert response.json() == {"detail": "Forbidden"}
    assert_unauthenticated(auth_client.get("/_test/admin"))


@pytest.mark.parametrize(
    ("who", "enterprise", "expected"),
    [
        (MEMBER, None, Scope("enterprise", ENTERPRISE)),
        (MEMBER, str(OTHER_ENTERPRISE), Scope("enterprise", ENTERPRISE)),
        (MEMBER, "unassigned", Scope("enterprise", ENTERPRISE)),
        (MEMBER, "not-a-uuid", Scope("enterprise", ENTERPRISE)),
        (KEY, None, Scope("enterprise", ENTERPRISE)),
        (KEY, str(OTHER_ENTERPRISE), Scope("enterprise", ENTERPRISE)),
        (ADMIN, None, Scope("all")),
        (ADMIN, "unassigned", Scope("unassigned")),
        (ADMIN, str(OTHER_ENTERPRISE), Scope("enterprise", OTHER_ENTERPRISE)),
        (SERVICE, None, Scope("all")),
        (SERVICE, "unassigned", Scope("unassigned")),
        (SERVICE, str(OTHER_ENTERPRISE), Scope("enterprise", OTHER_ENTERPRISE)),
    ],
)
def test_read_scope_table(who, enterprise, expected):
    assert who.read_scope(enterprise) == expected


@pytest.mark.parametrize("who", [ADMIN, SERVICE])
@pytest.mark.parametrize(
    "enterprise",
    [
        "",
        "all",
        "not-a-uuid",
        "Unassigned",
        "{" + str(OTHER_ENTERPRISE) + "}",
        "urn:uuid:" + str(OTHER_ENTERPRISE),
        " " + str(OTHER_ENTERPRISE),
        str(OTHER_ENTERPRISE) + " ",
        str(OTHER_ENTERPRISE).replace("-", ""),
    ],
)
def test_platform_read_scope_rejects_other_strings(who, enterprise):
    with pytest.raises(ValueError):
        who.read_scope(enterprise)


@pytest.mark.parametrize("who", [ADMIN, SERVICE])
def test_platform_read_scope_accepts_an_uppercase_canonical_uuid(who):
    assert who.read_scope(str(OTHER_ENTERPRISE).upper()) == Scope("enterprise", OTHER_ENTERPRISE)


def test_write_enterprise_id_is_own_enterprise_or_none():
    assert MEMBER.write_enterprise_id() == ENTERPRISE
    assert KEY.write_enterprise_id() == ENTERPRISE
    assert ADMIN.write_enterprise_id() is None
    assert SERVICE.write_enterprise_id() is None


def test_scope_predicates():
    assert Scope("enterprise", ENTERPRISE).predicate() == ("enterprise_id = %s", (ENTERPRISE,))
    assert Scope("enterprise", ENTERPRISE).predicate("r.enterprise_id") == (
        "r.enterprise_id = %s",
        (ENTERPRISE,),
    )
    assert Scope("unassigned").predicate() == ("enterprise_id IS NULL", ())
    assert Scope("all").predicate() == ("TRUE", ())


def test_auth_config_defaults_to_required():
    assert AuthConfig.from_environ({}) == AuthConfig("required", None)


def test_auth_config_reads_mode_and_service_token():
    config = AuthConfig.from_environ(
        {"AGENTWATCH_AUTH_MODE": "open", "AGENTWATCH_SERVICE_TOKEN": "t" * 16}
    )

    assert config == AuthConfig("open", "t" * 16)


def test_auth_config_treats_empty_service_token_as_unset():
    assert AuthConfig.from_environ({"AGENTWATCH_SERVICE_TOKEN": ""}).service_token is None


@pytest.mark.parametrize("mode", ["sometimes", "", "OPEN", "Required"])
def test_auth_config_rejects_unknown_mode(mode):
    with pytest.raises(ValueError, match="AGENTWATCH_AUTH_MODE"):
        AuthConfig.from_environ({"AGENTWATCH_AUTH_MODE": mode})


def test_auth_config_rejects_short_service_token_without_echoing_it():
    short = "s" * 15
    with pytest.raises(ValueError, match="AGENTWATCH_SERVICE_TOKEN") as error:
        AuthConfig.from_environ({"AGENTWATCH_SERVICE_TOKEN": short})

    assert short not in str(error.value)


def test_auth_config_rejects_an_over_long_service_token_without_echoing_it():
    longest = "s" * MAX_PRESENTED_TOKEN_LENGTH
    assert AuthConfig.from_environ({"AGENTWATCH_SERVICE_TOKEN": longest}).service_token == longest
    too_long = longest + "s"
    with pytest.raises(ValueError, match="AGENTWATCH_SERVICE_TOKEN") as error:
        AuthConfig.from_environ({"AGENTWATCH_SERVICE_TOKEN": too_long})

    assert too_long not in str(error.value)


def test_auth_config_rejects_a_service_token_that_is_not_utf8_without_echoing_it():
    # os.environ decodes undecodable bytes to lone surrogates; such a token could never match.
    token = "s" * 20 + "\udcff"
    with pytest.raises(ValueError, match="AGENTWATCH_SERVICE_TOKEN") as error:
        AuthConfig.from_environ({"AGENTWATCH_SERVICE_TOKEN": token})

    assert token not in str(error.value)


@pytest.mark.parametrize(
    ("value", "allowed"), [(None, False), ("", False), ("0", False), ("1", True)]
)
def test_auth_config_reads_the_open_mode_enterprise_override(value, allowed):
    environ = {"AGENTWATCH_AUTH_MODE": "open"}
    if value is not None:
        environ["AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES"] = value

    assert AuthConfig.from_environ(environ).allow_open_with_enterprises is allowed


@pytest.mark.parametrize("value", ["yes", "true", " 1"])
def test_auth_config_rejects_an_unknown_open_mode_override(value):
    with pytest.raises(ValueError, match="AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES"):
        AuthConfig.from_environ({"AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES": value})


def test_service_token_comparison_handles_unset_and_unencodable_values():
    assert is_service_token("a" * 20, "a" * 20)
    assert not is_service_token("a" * 20, "b" * 20)
    assert not is_service_token("a" * 20, None)
    assert not is_service_token("\ud800" * 20, "a" * 20)
