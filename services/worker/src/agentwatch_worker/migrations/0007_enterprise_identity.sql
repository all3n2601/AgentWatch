-- Adds the enterprise identity tables and tenant columns, and REPLACES the global request_id,
-- record_id and change_id uniqueness with per-enterprise / per-run uniqueness (the old
-- UNIQUE(request_id) and two primary keys are dropped and cannot be restored once enterprises
-- share ids). Existing runs keep enterprise_id NULL (legacy, unscoped); no row is rewritten or
-- deleted.
CREATE TABLE enterprises (
    enterprise_id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE users (
    user_id UUID PRIMARY KEY,
    email TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('platform_admin', 'enterprise_member')),
    enterprise_id UUID REFERENCES enterprises(enterprise_id),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'deactivated')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((role = 'platform_admin') = (enterprise_id IS NULL))
);
CREATE UNIQUE INDEX users_email_lower ON users (lower(email));
CREATE TABLE invites (
    token_hash TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('platform_admin', 'enterprise_member')),
    enterprise_id UUID REFERENCES enterprises(enterprise_id),
    expires_at TIMESTAMPTZ NOT NULL,
    accepted_at TIMESTAMPTZ,
    created_by UUID REFERENCES users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((role = 'platform_admin') = (enterprise_id IS NULL))
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE TABLE api_keys (
    key_id UUID PRIMARY KEY,
    enterprise_id UUID NOT NULL REFERENCES enterprises(enterprise_id),
    name TEXT NOT NULL,
    visible_prefix TEXT NOT NULL,
    key_hash TEXT UNIQUE NOT NULL,
    created_by UUID REFERENCES users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);
-- Append-only: application code only inserts; rows are never updated or deleted.
CREATE TABLE audit_events (
    event_id BIGSERIAL PRIMARY KEY,
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_user_id UUID,
    enterprise_id UUID,
    action TEXT NOT NULL,
    target TEXT,
    detail JSONB NOT NULL DEFAULT '{}'
);

ALTER TABLE live_runs ADD COLUMN enterprise_id UUID REFERENCES enterprises(enterprise_id);
ALTER TABLE runs ADD COLUMN enterprise_id UUID REFERENCES enterprises(enterprise_id);

-- 0002 declared request_id UNIQUE inline; PostgreSQL named it live_runs_request_id_key.
-- Registration idempotency is now scoped to the enterprise (NULL = legacy unscoped runs).
ALTER TABLE live_runs DROP CONSTRAINT live_runs_request_id_key;
CREATE UNIQUE INDEX live_runs_request_per_enterprise ON live_runs (
    COALESCE(enterprise_id, '00000000-0000-0000-0000-000000000000'::uuid), request_id
);
CREATE INDEX live_runs_enterprise_sequence ON live_runs (enterprise_id, sequence DESC);

-- Supporting indexes: the partial index serves the login failure count; the rest cover
-- the foreign-key lookups used by session revocation, user and key listing and run scoping.
CREATE INDEX audit_events_login_failures ON audit_events (target, at) WHERE action = 'login.failed';
CREATE INDEX sessions_user ON sessions (user_id);
CREATE INDEX users_enterprise ON users (enterprise_id);
CREATE INDEX api_keys_enterprise ON api_keys (enterprise_id);
CREATE INDEX runs_enterprise ON runs (enterprise_id);

-- Client-supplied record and change UUIDs are unique per run, not globally: two enterprises
-- may replay the same journal, and a global key would reveal that an id exists elsewhere.
-- No foreign key references either column, and no row is rewritten.
ALTER TABLE live_records DROP CONSTRAINT live_records_pkey, ADD PRIMARY KEY (run_id, record_id);
ALTER TABLE live_run_changes
    DROP CONSTRAINT live_run_changes_pkey, ADD PRIMARY KEY (run_id, change_id);
