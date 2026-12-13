-- The community's monthly charge policy. Close Period End runs this policy
-- before it closes the period, so a month cannot close without its charge.
-- It is chosen in Administration Settings; NULL means no monthly run is set.
ALTER TABLE community
    ADD COLUMN IF NOT EXISTS monthly_charge_policy_id uuid
        REFERENCES charge_policy(id) ON DELETE SET NULL;
