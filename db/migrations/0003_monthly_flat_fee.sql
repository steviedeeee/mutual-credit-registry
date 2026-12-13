-- Flat fees belong to the monthly run, not to the transaction fee. A
-- transaction fee is a percentage of the payment; a flat fee is charged once
-- per period. If both a flat fee and demurrage are set, the flat fee is applied
-- first and demurrage is calculated on the balance after it.

ALTER TABLE community
    DROP CONSTRAINT IF EXISTS community_transaction_fee_kind_check;
ALTER TABLE community
    ADD CONSTRAINT community_transaction_fee_kind_check
    CHECK (transaction_fee_kind IN ('none', 'percent'));

ALTER TABLE community
    DROP CONSTRAINT IF EXISTS community_transaction_fee_amount_minor_check;
ALTER TABLE community
    DROP COLUMN IF EXISTS transaction_fee_amount_minor;

ALTER TABLE community
    ADD COLUMN IF NOT EXISTS monthly_flat_fee_policy_id uuid
        REFERENCES charge_policy(id) ON DELETE SET NULL;
