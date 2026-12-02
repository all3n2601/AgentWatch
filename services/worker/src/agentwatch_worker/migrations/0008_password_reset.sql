-- Admin-issued password resets reuse the invite machinery (token hash, expiry, single use).
-- `purpose` keeps the two token kinds apart: accept-invite only consumes 'invite' rows and
-- reset-password only 'password_reset' rows. A reset row carries the target user and a copy of
-- that user's email, role and enterprise. Existing rows become 'invite' with no user; no row is
-- rewritten beyond the column default.
ALTER TABLE invites
    ADD COLUMN purpose TEXT NOT NULL DEFAULT 'invite'
        CHECK (purpose IN ('invite', 'password_reset')),
    ADD COLUMN user_id UUID REFERENCES users(user_id),
    ADD CONSTRAINT invites_reset_has_user CHECK ((purpose = 'password_reset') = (user_id IS NOT NULL));
CREATE INDEX invites_user ON invites (user_id) WHERE user_id IS NOT NULL;
