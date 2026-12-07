-- What a platform admin declares about an enterprise when onboarding it: its company details,
-- people, infrastructure (clusters, GPUs), workloads and limits. The document is validated by the
-- worker before it is stored (agentwatch_worker/enterprise_profile.py) and is declared, never
-- measured. One row per enterprise, created with or after the enterprise. Additive: no existing
-- table or row changes, and the table can be dropped without affecting any other data.
CREATE TABLE enterprise_profiles (
    enterprise_id UUID PRIMARY KEY REFERENCES enterprises(enterprise_id),
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    profile JSONB NOT NULL CHECK (jsonb_typeof(profile) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- A reader hands this back when it saves, so an edit made in between is refused, not lost.
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by UUID REFERENCES users(user_id)
);
