# AgentWatch Python SDK

Producer models and a synchronous client for the AgentWatch live API
(`live-contracts-v1`). Python 3.13 or later; the only dependency is pydantic.

## Install

From a checkout of this repository:

```bash
uv pip install ./packages/sdk-python      # or: pip install ./packages/sdk-python
```

Enterprise members download a built wheel from Settings > SDK in the web app (an operator builds
it with `make sdk-wheel`; see [enterprise accounts](../../docs/enterprise-accounts.md#the-sdk-download)).
Install that file with `pip install ./agentwatch_sdk-<version>-py3-none-any.whl`.

## Authenticate

Create an SDK key in the web app under Settings > SDK keys; it is shown once. The client
sends it as `Authorization: Bearer <key>`:

```bash
export AGENTWATCH_API_URL=https://agentwatch.example.com
export AGENTWATCH_API_KEY=aw_live_...        # never commit this
```

```python
from agentwatch_sdk import LiveClient

client = LiveClient()  # reads AGENTWATCH_API_URL and AGENTWATCH_API_KEY
client = LiveClient("https://agentwatch.example.com", api_key=key)  # the arguments win
```

- The worker address is the `base_url` argument, else `AGENTWATCH_API_URL`. There is no default:
  with neither (a blank variable counts as unset) `LiveClient()` raises `ValueError`. It must be
  an `http` or `https` address, optionally with a path, and without a username, password, query
  or fragment; a bad value raises `ValueError` without repeating the text. Existing
  `LiveClient("https://...")` calls are unchanged.

- With neither the argument nor a non-empty `AGENTWATCH_API_KEY`, no `Authorization` header is
  sent. A worker in the default `required` mode then answers `401`.
- The key is read once, when the client is built. A key with whitespace, a newline (common when
  pasted from a file) or non-ASCII characters raises `ValueError` instead of being sent.
- The key is sent only to the base URL you give, and never forwarded across a redirect. Use
  `https://` for any address that is not on a private network: over plain `http://` the key
  travels unencrypted. If the address redirects (for example `http://` to `https://`), the
  retry has no key and the `401` message says the request was redirected and names the final
  address to use as `AGENTWATCH_API_URL`.
- The key never appears in `repr(client)`, in exceptions or in the SDK's messages. Do not log it.
- A `401` or `403` raises `AgentWatchAuthError`, a subclass of `urllib.error.HTTPError` (`.status`
  and `.code` hold the status). Its message says whether a key was sent and points to
  `AGENTWATCH_API_KEY` and Settings > SDK keys. A `404` for a run is also what another
  enterprise's run looks like, so check the key belongs to the enterprise that recorded it.

Runs recorded with a key belong to that key's enterprise. Members of other enterprises cannot
read them.

Check which enterprise a key records into before you record anything:

```python
identity = client.whoami()
print(identity.kind)  # "sdk_key"
print(identity.enterprise.name if identity.enterprise else "none (runs are unassigned)")
print(identity.key.visible_prefix if identity.key else None)  # never the full key
```

`whoami()` reports what the worker resolved for the credential: `kind` (`sdk_key`,
`platform_service`, `platform_admin` or `member`), the `enterprise` (`enterprise_id`, `name`,
`status`) and, for an SDK key, the `key` (`key_id`, `name`, `visible_prefix`). The platform
service token, and open mode without a credential, report `platform_service` with `enterprise`
`None`: runs recorded with them are unassigned. (A valid key sent to an open-mode worker still
reports `sdk_key` with its enterprise.) A revoked or unknown key still raises
`AgentWatchAuthError` (`401`), and a suspended enterprise raises it with `403`.

## Record a run

[`examples/record_run.py`](examples/record_run.py) registers a run, records one step with its
queue delay, wall time and process CPU time, and completes the run:

```bash
python packages/sdk-python/examples/record_run.py --model qwen3:1.7b
```

`--model` (or `RunCreate(model=...)`) is an optional label of at most 128 characters without
control characters. It is recorded as given with the run's registration (the run's record in the
API holds it) and is never inferred; a run without one is registered with no model. The web
Home groups an enterprise's runs by this label, listing runs without one as "No model recorded";
the label is the producer's claim, not a verified model identity. Retrying a registration with
the same `request_id` but a different `model` is a `409` conflict, like any other changed
registration field.

The client does not retry. After an uncertain outcome (a timeout, a dropped connection), resend
the same registration, record or change with the identities you kept; the API treats exact
retries as idempotent. See [live ingestion](../../docs/live-ingestion.md) for the full contract,
bounds and limits.
