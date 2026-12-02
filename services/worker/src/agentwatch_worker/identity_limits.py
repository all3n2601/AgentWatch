"""Named lifetimes and bounds for enterprise identity."""

SESSION_ABSOLUTE_SECONDS = 604_800
SESSION_IDLE_SECONDS = 43_200
INVITE_SECONDS = 604_800
LOGIN_FAILURE_LIMIT = 10
LOGIN_FAILURE_WINDOW_SECONDS = 900
KEY_USED_UPDATE_SECONDS = 300
MIN_PASSWORD_LENGTH = 12
# Counts characters, not bytes.
MAX_PASSWORD_LENGTH = 256
# Bounds on one login transaction: a same-key flood queues on the per-key lock for at most
# the lock timeout, then fails as rate limited instead of piling up connections.
LOGIN_LOCK_TIMEOUT_SECONDS = 3
LOGIN_STATEMENT_TIMEOUT_SECONDS = 5

# Unauthenticated login, accept-invite and reset-password each cost one argon2 hash or
# verification. At most this many run at once per worker process; a request that cannot get a
# slot within the wait is refused as rate limited rather than queueing threads and memory
# behind the hashes.
AUTH_HASH_CONCURRENCY = 4
AUTH_HASH_WAIT_SECONDS = 2

# Routes that issue, manage or revoke credentials. Their bodies are tiny and are redacted
# from validation and storage errors, so a password or token never reaches a response.
IDENTITY_API_PREFIXES = ("/v1/auth/", "/v1/admin/", "/v1/enterprise/")
