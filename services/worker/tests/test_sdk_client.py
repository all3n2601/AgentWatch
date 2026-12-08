"""The Python SDK presents an API key, keeps it out of every message, and reaches the worker."""

import importlib.util
import json
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from uuid import UUID, uuid4

import pytest
import uvicorn
from agentwatch_sdk import AgentWatchAuthError, LiveClient
from agentwatch_sdk.live import RunCreate

KEY = "aw_live_" + "Zq7" * 12
ENV_KEY = "aw_live_" + "Env" * 12
API_KEY_VARIABLE = "AGENTWATCH_API_KEY"
RUN_ID = "11111111-1111-4111-8111-111111111111"
LIST_BODY = json.dumps({"runs": [], "next_cursor": None}).encode()


@dataclass
class FakeServer:
    """A threaded HTTP server that records request headers and answers a scripted status."""

    url: str
    seen: list[dict[str, str]] = field(default_factory=list)
    seen_paths: list[str] = field(default_factory=list)
    status: int = 200
    body: bytes = LIST_BODY
    redirect_to: str | None = None


@pytest.fixture
def fake_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state: FakeServer = self.server.state  # type: ignore[attr-defined]
            state.seen.append({name.lower(): value for name, value in self.headers.items()})
            state.seen_paths.append(self.path)
            if state.redirect_to is not None:
                self.send_response(307)
                self.send_header("Location", state.redirect_to)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(state.body)))
            self.end_headers()
            self.wfile.write(state.body)

        def log_message(self, *_args):
            pass

    servers = []

    def start(**options) -> FakeServer:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        state = FakeServer(url=f"http://127.0.0.1:{server.server_port}", **options)
        server.state = state  # type: ignore[attr-defined]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return state

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def authorization(server: FakeServer) -> str | None:
    return server.seen[-1].get("authorization")


def test_whoami_sends_bearer_and_parses(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    body = {
        "kind": "sdk_key",
        "enterprise": {"enterprise_id": RUN_ID, "name": "Acme", "status": "active"},
        "key": {"key_id": RUN_ID, "name": "acme sdk", "visible_prefix": "aw_live_Zq7"},
    }
    server = fake_server(body=json.dumps(body).encode())
    identity = LiveClient(server.url, api_key=KEY).whoami()
    assert server.seen_paths[-1] == "/v1/live/whoami"
    assert authorization(server) == f"Bearer {KEY}"
    assert identity.kind == "sdk_key"
    assert identity.enterprise is not None and identity.enterprise.name == "Acme"
    assert identity.key is not None and identity.key.visible_prefix == "aw_live_Zq7"


def test_whoami_401_raises_auth_error(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=401, body=b'{"detail":"Authentication required"}')
    with pytest.raises(AgentWatchAuthError) as raised:
        LiveClient(server.url, api_key=KEY).whoami()
    assert raised.value.status == 401
    assert KEY not in str(raised.value)


def test_client_sends_bearer_from_argument_and_env(fake_server, monkeypatch):
    server = fake_server()
    monkeypatch.setenv(API_KEY_VARIABLE, ENV_KEY)
    LiveClient(server.url).list_runs()
    assert authorization(server) == f"Bearer {ENV_KEY}"
    LiveClient(server.url, api_key=KEY).list_runs()
    assert authorization(server) == f"Bearer {KEY}"
    monkeypatch.delenv(API_KEY_VARIABLE)
    LiveClient(server.url).list_runs()
    assert authorization(server) is None
    # An empty variable (as copied from .env.example) means no key, not an empty bearer.
    monkeypatch.setenv(API_KEY_VARIABLE, "")
    LiveClient(server.url).list_runs()
    assert authorization(server) is None


API_URL_VARIABLE = "AGENTWATCH_API_URL"


def test_explicit_base_url_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv(API_URL_VARIABLE, "http://from-env.example")
    assert LiveClient("http://explicit.example").base_url == "http://explicit.example"


def test_base_url_comes_from_the_environment_when_not_passed(monkeypatch):
    monkeypatch.setenv(API_URL_VARIABLE, "https://worker.example:8090/api")
    assert LiveClient().base_url == "https://worker.example:8090/api"
    client = LiveClient(timeout_seconds=3)
    assert client.base_url == "https://worker.example:8090/api"
    assert client.timeout_seconds == 3


def test_environment_url_is_trimmed_of_whitespace_and_a_trailing_slash(monkeypatch):
    # A value copied from a file usually ends in a newline.
    monkeypatch.setenv(API_URL_VARIABLE, " http://worker.example/\n")
    assert LiveClient().base_url == "http://worker.example"


@pytest.mark.parametrize("value", [None, "", "   ", "\n\t "])
def test_no_url_is_a_clear_error_naming_the_argument_and_variable(value, monkeypatch):
    if value is None:
        monkeypatch.delenv(API_URL_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(API_URL_VARIABLE, value)
    with pytest.raises(ValueError, match="no worker URL: pass base_url or set AGENTWATCH_API_URL"):
        LiveClient()


def test_an_empty_environment_value_does_not_replace_an_explicit_url(monkeypatch):
    monkeypatch.setenv(API_URL_VARIABLE, "")
    assert LiveClient("http://x").base_url == "http://x"


def test_positional_arguments_keep_their_order(monkeypatch):
    monkeypatch.delenv(API_URL_VARIABLE, raising=False)
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    client = LiveClient("http://x/", 5, KEY)
    assert (client.base_url, client.timeout_seconds) == ("http://x", 5)
    assert "aw_live" not in repr(client) and "base_url='http://x'" in repr(client)


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://worker.example",
        "worker.example:8090",
        "//worker.example",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "http://",
        "http:///path",
        "http://worker.example:0",
        "http://worker.example:notaport",
        "http://[::1",
        "http://worker.example/a b",
        "",
    ],
)
def test_an_unusable_url_is_refused_from_the_argument_and_the_environment(bad_url, monkeypatch):
    monkeypatch.delenv(API_URL_VARIABLE, raising=False)
    with pytest.raises(ValueError, match=r"^base_url must be an http\(s\) URL"):
        LiveClient(bad_url)
    if bad_url.strip():
        monkeypatch.setenv(API_URL_VARIABLE, bad_url)
        with pytest.raises(ValueError, match=rf"^{API_URL_VARIABLE} must be an http\(s\) URL"):
            LiveClient()


@pytest.mark.parametrize(
    "secret_url",
    [
        "http://admin:hunter2@worker.example",
        "https://hunter2@worker.example/api",
        "https://worker.example/api?token=hunter2",
        "https://worker.example/api#hunter2",
        "https://worker.example/api?",
        "ftp://admin:hunter2@worker.example",
    ],
)
def test_credentials_in_a_url_are_refused_without_being_echoed(secret_url, monkeypatch):
    monkeypatch.delenv(API_URL_VARIABLE, raising=False)
    with pytest.raises(ValueError) as from_argument:
        LiveClient(secret_url)
    monkeypatch.setenv(API_URL_VARIABLE, secret_url)
    with pytest.raises(ValueError) as from_environment:
        LiveClient()
    for error in (from_argument, from_environment):
        assert "hunter2" not in str(error.value)
        assert "hunter2" not in repr(error.value)
        assert error.value.__cause__ is None or "hunter2" not in str(error.value.__cause__)
        assert error.value.__suppress_context__ or error.value.__context__ is None


def test_url_from_the_environment_does_not_change_key_handling(fake_server, monkeypatch):
    server = fake_server()
    monkeypatch.setenv(API_URL_VARIABLE, server.url)
    monkeypatch.setenv(API_KEY_VARIABLE, ENV_KEY)
    LiveClient().list_runs()
    assert authorization(server) == f"Bearer {ENV_KEY}"
    LiveClient(api_key=KEY).list_runs()
    assert authorization(server) == f"Bearer {KEY}"
    monkeypatch.delenv(API_KEY_VARIABLE)
    LiveClient().list_runs()
    assert authorization(server) is None


def test_key_is_read_when_the_client_is_built_not_per_request(fake_server, monkeypatch):
    server = fake_server()
    monkeypatch.setenv(API_KEY_VARIABLE, ENV_KEY)
    client = LiveClient(server.url)
    monkeypatch.setenv(API_KEY_VARIABLE, "aw_live_changed")
    client.list_runs()
    assert authorization(server) == f"Bearer {ENV_KEY}"


def test_key_is_never_in_repr_or_errors(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=401, body=b'{"detail":"Authentication required"}')
    client = LiveClient(server.url, api_key=KEY)
    assert KEY not in repr(client) and KEY not in str(client)
    assert KEY[:12] not in repr(client)
    with pytest.raises(AgentWatchAuthError) as raised:
        client.list_runs()
    error: BaseException | None = raised.value
    chain = []
    while error is not None:
        chain.append(error)
        error = error.__cause__ or error.__context__
    for item in chain:
        for text in (str(item), repr(item), getattr(item, "reason", "") or ""):
            assert KEY not in text
            assert KEY[8:] not in text
    assert all(KEY not in str(value) for value in vars(raised.value).values() if value is not None)


@pytest.mark.parametrize(
    "bad_key",
    [
        "aw_live_abc\n",
        "aw_live_abc\r\nX-Injected: 1",
        " aw_live_abc",
        "aw_live abc",
        "aw_live_\tabc",
        "aw_live_ключ",
        "aw_live_abc\x00",
        "aw_live_abc\x7f",
        "",
    ],
)
def test_key_with_newline_or_non_ascii_is_rejected_at_construction(bad_key, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    with pytest.raises(ValueError) as raised:
        LiveClient("http://127.0.0.1:1", api_key=bad_key)
    message = str(raised.value)
    assert "api_key" in message
    assert bad_key.strip() not in message or bad_key.strip() == ""
    assert "aw_live_" not in message


@pytest.mark.parametrize("bad_key", ["aw_live_abc\n", "aw_live_ключ", "two words"])
def test_bad_key_in_the_environment_is_rejected_naming_the_variable(bad_key, monkeypatch):
    monkeypatch.setenv(API_KEY_VARIABLE, bad_key)
    with pytest.raises(ValueError) as raised:
        LiveClient("http://127.0.0.1:1")
    assert API_KEY_VARIABLE in str(raised.value)
    assert "aw_live_" not in str(raised.value)


def test_key_length_is_capped(monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    LiveClient("http://127.0.0.1:1", api_key="k" * 512)
    with pytest.raises(ValueError, match="1 to 512") as raised:
        LiveClient("http://127.0.0.1:1", api_key="k" * 513)
    assert "kkkk" not in str(raised.value)
    monkeypatch.setenv(API_KEY_VARIABLE, "k" * 513)
    with pytest.raises(ValueError, match=API_KEY_VARIABLE):
        LiveClient("http://127.0.0.1:1")


def test_auth_error_closes_the_response_it_replaces(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    closed = []
    original = HTTPError.close

    def recording_close(self):
        closed.append(self.code)
        original(self)

    monkeypatch.setattr(HTTPError, "close", recording_close)
    server = fake_server(status=401)
    with pytest.raises(AgentWatchAuthError):
        LiveClient(server.url).list_runs()
    assert 401 in closed


def test_non_string_key_is_rejected(monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    with pytest.raises(ValueError):
        LiveClient("http://127.0.0.1:1", api_key=b"aw_live_abc")  # type: ignore[arg-type]


@pytest.mark.parametrize("status", [401, 403])
def test_401_and_403_raise_auth_error_naming_the_variable_not_the_key(
    fake_server, monkeypatch, status
):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=status, body=b'{"detail":"nope"}')
    with pytest.raises(AgentWatchAuthError) as raised:
        LiveClient(server.url, api_key=KEY).list_runs()
    error = raised.value
    assert isinstance(error, HTTPError)
    assert error.status == status
    assert error.code == status
    message = str(error)
    assert str(status) in message
    assert API_KEY_VARIABLE in message
    assert "Settings" in message
    assert KEY not in message


def test_auth_error_without_a_key_says_none_was_sent(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=401)
    with pytest.raises(AgentWatchAuthError) as raised:
        LiveClient(server.url).list_runs()
    assert "no API key was sent" in str(raised.value)
    assert API_KEY_VARIABLE in str(raised.value)


@pytest.mark.parametrize("status", [404, 409, 422, 500, 503])
def test_other_statuses_keep_the_plain_http_error(fake_server, monkeypatch, status):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=status, body=b'{"detail":"other"}')
    with pytest.raises(HTTPError) as raised:
        LiveClient(server.url, api_key=KEY).list_runs()
    assert not isinstance(raised.value, AgentWatchAuthError)
    assert raised.value.code == status


def test_key_is_not_forwarded_to_a_redirect_target(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    elsewhere = fake_server()
    origin = fake_server(redirect_to=elsewhere.url + "/v1/live/runs")
    LiveClient(origin.url, api_key=KEY).list_runs()
    assert authorization(origin) == f"Bearer {KEY}"
    assert elsewhere.seen
    assert "authorization" not in elsewhere.seen[-1]


def test_redirected_rejection_says_the_key_was_not_forwarded(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    elsewhere = fake_server(status=401, body=b'{"detail":"no"}')
    origin = fake_server(redirect_to=f"{elsewhere.url}/v1/live/runs?token=hunter2&limit=50")
    with pytest.raises(AgentWatchAuthError) as raised:
        LiveClient(origin.url, api_key=KEY).list_runs()
    message = str(raised.value)
    assert "redirected to " + elsewhere.url + "/v1/live/runs." in message
    assert "was not forwarded" in message
    assert f"Use {elsewhere.url} as AGENTWATCH_API_URL" in message
    assert "rejected the API key" not in message
    assert KEY not in message
    assert "hunter2" not in message and "token=" not in message
    assert "authorization" not in elsewhere.seen[-1]


def test_unredirected_rejection_keeps_the_key_advice(fake_server, monkeypatch):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    server = fake_server(status=401, body=b'{"detail":"no"}')
    with pytest.raises(AgentWatchAuthError) as raised:
        LiveClient(server.url, api_key=KEY).list_runs()
    assert "redirected" not in str(raised.value)
    assert "Settings > SDK keys" in str(raised.value)


# ---- end to end: a key made through the identity store, a real worker in required mode ----


@pytest.fixture
def worker_url(tenants):
    """Serve the already-initialised worker app (required mode, isolated schema) over HTTP."""
    from agentwatch_worker.app import app

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # The `tenants` fixture's TestClient owns startup and shutdown, so uvicorn skips lifespan.
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("Worker did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=15)


def sdk_registration(model: str | None = None) -> RunCreate:
    return RunCreate.model_validate(
        {
            "contract_version": "live-contracts-v1",
            "request_id": str(uuid4()),
            "task_id": "sdk-e2e-v1",
            "configuration_digest": "c" * 64,
            "clock_ids": ["sdk-clock"],
            "resources": [],
            "model": model,
        }
    )


def test_sdk_key_registers_run_under_its_enterprise(worker_url, tenants, auth_client):
    sdk = LiveClient(worker_url, api_key=tenants.first.key_token)
    created = sdk.create_run(sdk_registration("qwen3:1.7b"))
    assert created.created is True
    run_id = created.run_id

    # The owning enterprise reads it back through the SDK, with its model label.
    snapshot = sdk.get_run(run_id)
    assert snapshot.registration.model == "qwen3:1.7b"
    assert [r.run_id for r in sdk.list_runs().runs] == [run_id]

    # Another enterprise's key cannot see it, and its own history is empty.
    other = LiveClient(worker_url, api_key=tenants.second.key_token)
    with pytest.raises(HTTPError) as hidden:
        other.get_run(run_id)
    assert hidden.value.code == 404
    assert other.list_runs().runs == []

    # The platform admin sees it under the enterprise that owns the key.
    admin = auth_client.get(
        "/v1/live/runs",
        headers={"Authorization": f"Bearer {tenants.admin_token}"},
        params={"enterprise": str(tenants.first.enterprise_id)},
    )
    assert admin.status_code == 200
    runs = admin.json()["runs"]
    assert [r["run_id"] for r in runs] == [str(run_id)]
    assert runs[0]["registration"]["model"] == "qwen3:1.7b"
    other_scope = auth_client.get(
        "/v1/live/runs",
        headers={"Authorization": f"Bearer {tenants.admin_token}"},
        params={"enterprise": str(tenants.second.enterprise_id)},
    )
    assert other_scope.json()["runs"] == []
    with auth_client.app.state.store.connect() as conn:
        row = conn.execute(
            "SELECT enterprise_id FROM live_runs WHERE run_id=%s", (run_id,)
        ).fetchone()
    assert row["enterprise_id"] == tenants.first.enterprise_id


def test_sdk_whoami_reports_the_enterprise_of_its_key(worker_url, tenants):
    identity = LiveClient(worker_url, api_key=tenants.first.key_token).whoami()
    assert identity.kind == "sdk_key"
    assert identity.enterprise is not None
    assert identity.enterprise.enterprise_id == tenants.first.enterprise_id
    assert identity.key is not None and identity.key.key_id == tenants.first.key_id
    other = LiveClient(worker_url, api_key=tenants.second.key_token).whoami()
    assert other.enterprise is not None
    assert other.enterprise.enterprise_id == tenants.second.enterprise_id


def test_sdk_whoami_reports_a_revoked_key_as_an_auth_error(worker_url, tenants):
    tenant = tenants.first
    sdk = LiveClient(worker_url, api_key=tenant.key_token)
    assert sdk.whoami().kind == "sdk_key"
    tenants.identity.revoke_key(tenants.admin_id, tenant.key_id, tenant.enterprise_id)
    with pytest.raises(AgentWatchAuthError) as raised:
        sdk.whoami()
    assert raised.value.status == 401


def test_sdk_reads_state_counts_of_its_own_enterprise_only(worker_url, tenants):
    sdk = LiveClient(worker_url, api_key=tenants.first.key_token)
    sdk.create_run(sdk_registration("qwen3:1.7b"))

    own = sdk.run_state_counts()
    assert (own.total, own.queued) == (1, 1)
    assert own.first_created_at is not None and own.first_created_at == own.last_created_at
    other = LiveClient(worker_url, api_key=tenants.second.key_token).run_state_counts()
    assert (other.total, other.first_created_at) == (0, None)


def test_sdk_reads_the_run_analyses_of_its_own_enterprise(worker_url, tenants):
    sdk = LiveClient(worker_url, api_key=tenants.first.key_token)
    sdk.create_run(sdk_registration("qwen3:1.7b"))

    slow = sdk.slow_runs()
    assert (slow.analysed_runs, slow.slow_run_count) == (0, 0)  # a queued run has not ended
    paths = sdk.run_paths("sdk-e2e-v1", model_server="vllm")
    assert (paths.task_id, paths.model_server, paths.comparable) == (
        "sdk-e2e-v1",
        "vllm",
        False,
    )
    for bad in ("", " ", "x" * 129):
        with pytest.raises(ValueError):
            sdk.run_paths(bad)


def test_retry_with_the_same_key_is_idempotent_and_a_changed_model_conflicts(worker_url, tenants):
    sdk = LiveClient(worker_url, api_key=tenants.first.key_token)
    registration = sdk_registration("qwen3:1.7b")
    first = sdk.create_run(registration)
    again = sdk.create_run(registration)
    assert (again.run_id, again.created) == (first.run_id, False)
    with pytest.raises(HTTPError) as conflict:
        sdk.create_run(registration.model_copy(update={"model": "llama3"}))
    assert conflict.value.code == 409


def test_a_wrong_key_and_no_key_get_actionable_errors_from_a_required_worker(
    worker_url, tenants, monkeypatch
):
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    wrong = "aw_live_" + "x" * 40
    with pytest.raises(AgentWatchAuthError) as rejected:
        LiveClient(worker_url, api_key=wrong).list_runs()
    assert rejected.value.status == 401
    assert wrong not in str(rejected.value)
    assert API_KEY_VARIABLE in str(rejected.value)
    with pytest.raises(AgentWatchAuthError) as missing:
        LiveClient(worker_url).list_runs()
    assert missing.value.status == 401
    assert "no API key was sent" in str(missing.value)


def test_a_revoked_key_is_refused(worker_url, tenants, auth_client):
    revoked = tenants.identity.create_key(
        tenants.admin_id, tenants.first.enterprise_id, "short lived"
    )
    sdk = LiveClient(worker_url, api_key=revoked["token"])
    assert sdk.list_runs().runs == []
    tenants.identity.revoke_key(tenants.admin_id, revoked["key_id"], tenants.first.enterprise_id)
    with pytest.raises(AgentWatchAuthError) as raised:
        sdk.list_runs()
    assert raised.value.status == 401
    assert revoked["token"] not in str(raised.value)


def test_env_key_is_used_when_no_argument_is_given(worker_url, tenants, monkeypatch):
    monkeypatch.setenv(API_KEY_VARIABLE, tenants.first.key_token)
    created = LiveClient(worker_url).create_run(sdk_registration())
    assert isinstance(created.run_id, UUID)


def load_example():
    path = Path(__file__).resolve().parents[3] / "packages/sdk-python/examples/record_run.py"
    spec = importlib.util.spec_from_file_location("record_run_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_shipped_example_records_a_completed_run_against_a_real_worker(
    worker_url, tenants, monkeypatch, capsys
):
    example = load_example()
    monkeypatch.setenv("AGENTWATCH_API_URL", worker_url)
    monkeypatch.setenv(API_KEY_VARIABLE, tenants.first.key_token)
    monkeypatch.setattr(sys, "argv", ["record_run.py", "--model", "qwen3:1.7b"])
    assert example.main() == 0
    printed = capsys.readouterr().out
    assert printed.splitlines()[0] == "Recording as sdk_key, enterprise Acme"
    run_id = printed.split()[-1]
    snapshot = LiveClient(worker_url, api_key=tenants.first.key_token).get_run(UUID(run_id))
    assert snapshot.state == "completed"
    assert snapshot.registration.model == "qwen3:1.7b"
    assert snapshot.gaps == []
    (step,) = snapshot.steps
    assert step.event.state == "completed"
    assert step.timings.execution_seconds is not None


def test_the_shipped_example_says_a_service_token_records_unassigned_runs(
    worker_url, tenants, monkeypatch, capsys
):
    example = load_example()
    monkeypatch.setenv("AGENTWATCH_API_URL", worker_url)
    monkeypatch.setenv(API_KEY_VARIABLE, tenants.service_token)
    monkeypatch.setattr(sys, "argv", ["record_run.py"])
    assert example.main() == 0
    first_line = capsys.readouterr().out.splitlines()[0]
    assert first_line == "Recording as platform_service, enterprise none (runs are unassigned)"


def test_the_shipped_example_without_a_model_records_no_label(
    worker_url, tenants, monkeypatch, capsys
):
    example = load_example()
    monkeypatch.setenv("AGENTWATCH_API_URL", worker_url)
    monkeypatch.setenv(API_KEY_VARIABLE, tenants.first.key_token)
    monkeypatch.setattr(sys, "argv", ["record_run.py"])
    assert example.main() == 0
    run_id = capsys.readouterr().out.split()[-1]
    snapshot = LiveClient(worker_url, api_key=tenants.first.key_token).get_run(UUID(run_id))
    assert snapshot.registration.model is None


def test_the_shipped_example_reports_a_rejected_key_without_the_key(
    worker_url, tenants, monkeypatch, capsys
):
    example = load_example()
    wrong = "aw_live_" + "y" * 40
    monkeypatch.setenv("AGENTWATCH_API_URL", worker_url)
    monkeypatch.setenv(API_KEY_VARIABLE, wrong)
    monkeypatch.setattr(sys, "argv", ["record_run.py"])
    assert example.main() == 1
    printed = capsys.readouterr()
    assert wrong not in printed.out + printed.err
    assert API_KEY_VARIABLE in printed.err
