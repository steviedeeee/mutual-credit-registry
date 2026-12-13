-- Roles are per membership, not global. Every community has the full set and
-- several people may hold the same role. A login belongs to one membership;
-- a superuser is global.
--
-- Existing memberships default to 'member'. The global core_user.role remains
-- as a fallback for a login that is not linked to a membership, so an
-- installation can be upgraded without losing its staff access; the admin can
-- then assign the membership roles. The membership role is authoritative when
-- a login has one.

ALTER TABLE membership
    ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'member';

ALTER TABLE membership
    DROP CONSTRAINT IF EXISTS membership_role_check;
ALTER TABLE membership
    ADD CONSTRAINT membership_role_check
    CHECK (role IN ('member', 'recorder', 'accountant', 'trustee', 'administrator'));

CREATE INDEX IF NOT EXISTS membership_role_idx
    ON membership (community_id, role);
