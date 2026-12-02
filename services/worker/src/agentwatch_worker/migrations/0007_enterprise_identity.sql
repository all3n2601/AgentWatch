-- Additive enterprise identity and per-enterprise run identity. Existing runs keep
-- enterprise_id NULL (legacy, unscoped) and no history is rewritten or deleted.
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
