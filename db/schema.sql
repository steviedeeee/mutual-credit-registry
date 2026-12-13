-- =====================================================================
--  MultiLETS — Postgres schema
--
--  This file is the single source of truth for the ledger's structure and,
--  more importantly, for its CONSTRAINTS. It is deliberately independent of
--  any web framework: whichever stack is chosen (Django, FastAPI, Rails,
--  Next.js...) sits on top of this.
--
--  Design rules encoded here:
--    1. Every payment is a double-entry posting: the sum of its lines is 0.
--       Enforced by a DEFERRABLE CONSTRAINT TRIGGER, so an unbalanced
--       payment cannot be committed.
--    2. Because (1) holds, the sum of all balances in a community is
--       automatically zero. The legacy system's manual "System Analysis"
--       becomes a guarantee.
--    3. Every line's account must belong to the same community as the
--       payment, so the zero-sum property holds per community.
--    4. Money is integer minor units. No floats, no DECIMAL.
--    5. Nothing is deleted. Corrections are reversing payments.
--    6. Balances are DERIVED, never stored. There is no counter to drift.
-- =====================================================================

-- gen_random_uuid() is built into PostgreSQL core from 13 onwards, so no
-- extension is required and a non-superuser owner can apply this schema.

-- ---------------------------------------------------------------------
-- Community (a currency system). The legacy NETWORKS table.
-- ---------------------------------------------------------------------
CREATE TABLE community (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug                text NOT NULL UNIQUE,
    name                text NOT NULL,
    unit_name           text NOT NULL,
    -- The internal currency is pegged 1:1 to the national currency, which
    -- uses 2 decimals. The fixed scale is deliberate: the display and the
    -- charge arithmetic both assume it.
    decimal_scale       smallint NOT NULL DEFAULT 2
                        CHECK (decimal_scale = 2),
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'suspended', 'closed')),
    -- Legacy clause 7: members may see any member's balance and turnover.
    -- 'community' = all members, 'members_only' = logged-in members,
    -- 'private' = the member and administrators only.
    balance_visibility  text NOT NULL DEFAULT 'community'
                        CHECK (balance_visibility IN ('community', 'members_only', 'private')),
    contact_name        text,
    contact_email       text,
    contact_phone       text,
    -- Administration settings: the system's own address. Edited from the
    -- settings page, not the member roster.
    address_line1       text,
    address_line2       text,
    town                text,
    postcode            text,
    region              text,
    -- Transaction fee, taken at the time of a member-to-member payment.
    -- 'none' disables it. The fee is capped below the payment amount, so the
    -- receiver is never pushed into debt by it.
    transaction_fee_kind text NOT NULL DEFAULT 'none'
                        CHECK (transaction_fee_kind IN ('none', 'flat', 'percent')),
    transaction_fee_amount_minor bigint NOT NULL DEFAULT 0
                        CHECK (transaction_fee_amount_minor >= 0),
    transaction_fee_rate_bps integer NOT NULL DEFAULT 0
                        CHECK (transaction_fee_rate_bps >= 0),
    transaction_fee_payer_share_bps integer NOT NULL DEFAULT 5000
                        CHECK (transaction_fee_payer_share_bps BETWEEN 0 AND 10000),
    transaction_fee_receiver_share_bps integer NOT NULL DEFAULT 5000
                        CHECK (transaction_fee_receiver_share_bps BETWEEN 0 AND 10000),
    CONSTRAINT transaction_fee_shares_sum
        CHECK (transaction_fee_payer_share_bps
               + transaction_fee_receiver_share_bps = 10000),
    -- The "zero balance" guarantee: the community never creates currency.
    --
    -- Administration Account #1: the community's own account. Internal
    -- currency fees (the monthly demurrage, and any transaction fee) are
    -- credited here. The foreign key is added by ALTER TABLE below, after
    -- ledger_account exists: the two tables reference each other.
    administration_account_id uuid,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Member (a person, global across communities). Legacy ORIGINS table.
-- ---------------------------------------------------------------------
CREATE TABLE member (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    member_number       text NOT NULL UNIQUE,
    first_name          text NOT NULL DEFAULT '',
    last_name           text NOT NULL DEFAULT '',
    display_name        text,
    email               text,
    phone               text,
    alt_phone           text,
    address_line1       text,
    address_line2       text,
    town                text,
    postcode            text,
    region              text,
    photo_url           text,
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'dormant', 'expired')),
    joined_on           date,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Membership: a Member participating in a Community.
-- Legacy: the join part of the LEDGERS table.
-- ---------------------------------------------------------------------
CREATE TABLE membership (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    member_id           uuid NOT NULL REFERENCES member(id) ON DELETE RESTRICT,
    -- Per-community trading number (legacy ACCOUNTS.ACCOUNTID).
    member_number       text NOT NULL,
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'dormant', 'expired', 'closed')),
    charges_apply       boolean NOT NULL DEFAULT true,
    -- The member's ledger account in this community. The foreign key is
    -- added by ALTER TABLE below, after ledger_account exists: the two
    -- tables reference each other, and Postgres needs the referenced table
    -- to exist before a FK can be declared.
    account_id          uuid NOT NULL,
    opened_on           date NOT NULL DEFAULT CURRENT_DATE,
    closed_on           date,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (community_id, member_number),
    UNIQUE (community_id, member_id),
    CHECK (closed_on IS NULL OR closed_on >= opened_on)
);

-- ---------------------------------------------------------------------
-- Ledger account. Legacy had no equivalent: this is the piece that makes
-- real double entry possible.
--   member  - one per membership
--   system  - community's own accounts (membership fund, balance account,
--             rounding dust, trustee suspense)
--   income  / expense - national-currency side of the books
-- ---------------------------------------------------------------------
CREATE TABLE ledger_account (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    kind                text NOT NULL
                        CHECK (kind IN ('member', 'system')),
    name                text NOT NULL,
    membership_id       uuid REFERENCES membership(id) ON DELETE RESTRICT
                        DEFERRABLE INITIALLY DEFERRED,
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT member_account_has_membership
        CHECK ((kind = 'member') = (membership_id IS NOT NULL))
);

CREATE UNIQUE INDEX ledger_account_membership_uniq
    ON ledger_account (membership_id) WHERE membership_id IS NOT NULL;
CREATE INDEX ledger_account_community_idx ON ledger_account (community_id, kind);

-- Close the circular reference now that both tables exist. Deferred so a
-- community and its administration account can be created in either order
-- within one transaction.
ALTER TABLE community
    ADD CONSTRAINT community_administration_account_fk
    FOREIGN KEY (administration_account_id) REFERENCES ledger_account(id)
    DEFERRABLE INITIALLY DEFERRED;

-- Close the circular reference now that both tables exist. Deferred so a
-- membership and its account can be inserted in either order within one
-- transaction.
ALTER TABLE membership
    ADD CONSTRAINT membership_account_fk
    FOREIGN KEY (account_id) REFERENCES ledger_account(id)
    DEFERRABLE INITIALLY DEFERRED;

-- ---------------------------------------------------------------------
-- Period end cycle. Legacy SETUP.CLOSE_DATE / CLOSE_STATUS.
-- ---------------------------------------------------------------------
CREATE TABLE period (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    label               text NOT NULL,
    opens_on            date NOT NULL,
    closes_on           date NOT NULL,
    status              text NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'closing', 'closed')),
    closed_at           timestamptz,
    closed_by           text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (community_id, label),
    CHECK (closes_on >= opens_on)
);

CREATE INDEX period_community_status_idx ON period (community_id, status);

-- ---------------------------------------------------------------------
-- Payment: a recorded trade / charge / adjustment / reversal.
-- Legacy JOURNAL (stack) + JOUHIST (history), merged into one table with
-- a status column.
-- ---------------------------------------------------------------------
CREATE TABLE payment (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    -- value_date  = when the trade happened  (legacy POSTDATE)
    value_date          date NOT NULL,
    -- posted_at   = when it entered the ledger
    posted_at           timestamptz NOT NULL DEFAULT now(),
    description         text NOT NULL DEFAULT '',
    kind                text NOT NULL DEFAULT 'trade'
                        CHECK (kind IN ('trade', 'charge', 'adjustment', 'opening', 'reversal')),
    status              text NOT NULL DEFAULT 'recorded'
                        CHECK (status IN ('recorded', 'acknowledged', 'disputed',
                                          'reversed', 'void')),
    -- Legacy ACKTYPE was a 2-char magic string with no integrity; here it is
    -- a constrained enum, and the acknowledgement itself is a separate row.
    idempotency_key     text,
    -- A reversal points at the payment it reverses. Partial reversals are
    -- allowed via reverses_amount_minor.
    reverses_id         uuid REFERENCES payment(id) ON DELETE RESTRICT,
    reverses_amount_minor bigint,
    source              text NOT NULL DEFAULT 'manual',
    created_by          text,
    -- Clause 13: the trustee has directed that repayment be sought. The flag
    -- is on the payment, not a separate request record.
    trustee_requested   boolean NOT NULL DEFAULT false,
    trustee_requested_at timestamptz,
    trustee_requested_by text,
    trustee_request_note text NOT NULL DEFAULT '',
    charge_run_id       uuid,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX payment_idempotency_uniq
    ON payment (community_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX payment_reversal_uniq
    ON payment (reverses_id) WHERE reverses_id IS NOT NULL;
CREATE INDEX payment_community_date_idx
    ON payment (community_id, value_date DESC, id);
CREATE INDEX payment_status_idx ON payment (status) WHERE status IN ('disputed', 'recorded');

-- ---------------------------------------------------------------------
-- Payment line: one leg of a double-entry posting.
-- ---------------------------------------------------------------------
CREATE TABLE payment_line (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_id          uuid NOT NULL REFERENCES payment(id) ON DELETE RESTRICT,
    account_id          uuid NOT NULL REFERENCES ledger_account(id) ON DELETE RESTRICT,
    amount_minor        bigint NOT NULL CHECK (amount_minor <> 0),
    memo                text NOT NULL DEFAULT '',
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX payment_line_payment_idx ON payment_line (payment_id);
CREATE INDEX payment_line_account_idx ON payment_line (account_id);

-- ---------------------------------------------------------------------
-- CONSTRAINT 1: a payment's lines must sum to zero.
--
-- Deferred to COMMIT so the application can insert the lines of a payment
-- in any order, and so a multi-statement posting is validated atomically.
-- This is the guarantee the legacy system lacked.
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION assert_payment_balanced() RETURNS trigger AS $$
DECLARE
    target_payment uuid;
    total          bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target_payment := OLD.payment_id;
    ELSE
        target_payment := NEW.payment_id;
    END IF;

    SELECT COALESCE(SUM(amount_minor), 0) INTO total
      FROM payment_line
     WHERE payment_id = target_payment;

    IF total <> 0 THEN
        RAISE EXCEPTION
            'payment % is unbalanced by % minor units', target_payment, total
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payment_must_balance
    AFTER INSERT OR UPDATE OR DELETE ON payment_line
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_payment_balanced();

-- ---------------------------------------------------------------------
-- CONSTRAINT 2: every line's account must belong to the payment's
-- community, so the zero-sum property holds per community.
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION assert_line_community_matches() RETURNS trigger AS $$
DECLARE
    payment_community uuid;
    line_community    uuid;
BEGIN
    SELECT community_id INTO payment_community FROM payment WHERE id = NEW.payment_id;
    SELECT community_id INTO line_community FROM ledger_account WHERE id = NEW.account_id;

    IF payment_community IS DISTINCT FROM line_community THEN
        RAISE EXCEPTION
            'payment % belongs to community % but line account % belongs to community %',
            NEW.payment_id, payment_community, NEW.account_id, line_community
            USING ERRCODE = 'check_violation';
    END IF;
    -- A BEFORE trigger must return NEW. Returning NULL would silently
    -- discard the row.
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER payment_line_community_guard
    BEFORE INSERT OR UPDATE ON payment_line
    FOR EACH ROW EXECUTE FUNCTION assert_line_community_matches();

-- ---------------------------------------------------------------------
-- CONSTRAINT 3: a payment must have at least two lines (a transfer needs
-- two parties) and may not be a self-transfer.
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION assert_payment_wellformed() RETURNS trigger AS $$
DECLARE
    n            integer;
    n_accounts   integer;
BEGIN
    SELECT count(*), count(DISTINCT account_id) INTO n, n_accounts
      FROM payment_line WHERE payment_id = NEW.id;

    IF n < 2 THEN
        RAISE EXCEPTION 'payment % must have at least two lines, has %', NEW.id, n
            USING ERRCODE = 'check_violation';
    END IF;
    IF n_accounts < 2 THEN
        RAISE EXCEPTION 'payment % transfers to a single account', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payment_must_be_wellformed
    AFTER INSERT OR UPDATE ON payment
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION assert_payment_wellformed();

-- ---------------------------------------------------------------------
-- Balances are DERIVED, not stored. There is no counter to drift out of
-- step with the journal.
--
-- Legacy equivalent: the OBALANCE/CBALANCE/OTURNOVER/CTURNOVER columns on
-- the LEDGERS table, which the application maintained by hand and which
-- could silently disagree with JOURNAL.
-- ---------------------------------------------------------------------
CREATE VIEW account_balance AS
SELECT a.id                                        AS account_id,
       a.community_id,
       a.kind,
       a.name,
       a.membership_id,
       COALESCE(SUM(l.amount_minor), 0)::bigint    AS balance_minor,
       COALESCE(SUM(abs(l.amount_minor)), 0)::bigint AS turnover_minor,
       COUNT(DISTINCT l.payment_id)::integer        AS transaction_count
  FROM ledger_account a
  LEFT JOIN payment_line l ON l.account_id = a.id
 GROUP BY a.id, a.community_id, a.kind, a.name, a.membership_id;

-- Convenience view for the "System Analysis" report: the community must
-- always net to zero. This is the legacy manual's section 6, automated.
CREATE VIEW community_balance_check AS
SELECT c.id                                     AS community_id,
       c.unit_name,
       COALESCE(SUM(l.amount_minor), 0)::bigint AS net_minor,
       COUNT(DISTINCT l.payment_id)::integer    AS payments
  FROM community c
  LEFT JOIN ledger_account a ON a.community_id = c.id
  LEFT JOIN payment_line l    ON l.account_id = a.id
 GROUP BY c.id, c.unit_name;

-- ---------------------------------------------------------------------
-- Acknowledgement: the payee confirms receipt of a payment.
-- Legacy kept this in a parallel stack/history pair (ACKSTACK/ACKHIST)
-- with its own copy of the amount and description, free to disagree with
-- JOURNAL. Here it is a row attached to the payment it acknowledges.
-- ---------------------------------------------------------------------
CREATE TABLE acknowledgement (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_id          uuid NOT NULL REFERENCES payment(id) ON DELETE RESTRICT,
    acknowledged_by     uuid REFERENCES member(id) ON DELETE RESTRICT,
    acknowledged_at     timestamptz NOT NULL DEFAULT now(),
    method              text NOT NULL DEFAULT 'online'
                        CHECK (method IN ('online', 'in_person', 'phone', 'email', 'other')),
    outcome             text NOT NULL
                        CHECK (outcome IN ('acknowledged', 'disputed')),
    note                text NOT NULL DEFAULT ''
);

CREATE INDEX acknowledgement_payment_idx ON acknowledgement (payment_id);
CREATE UNIQUE INDEX acknowledgement_one_per_payment_uniq
    ON acknowledgement (payment_id);

-- ---------------------------------------------------------------------
-- Charge policy: demurrage / interest applied at period end.
-- Legacy SETUP had a single global rate; the 2004 architecture doc wanted
-- per-system rules. rate_bps is basis points (10000 = 100%).
-- ---------------------------------------------------------------------
CREATE TABLE charge_policy (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    name                text NOT NULL,
    -- 'demurrage'        negative interest charged on a member's positive
    --                    balance: the member pays, the community receives.
    --                    This is the usual charge, commonly 1% per month
    --                    (100 bps).
    -- 'flat_per_period'  a fixed amount charged once per period.
    kind                text NOT NULL
                        CHECK (kind IN ('demurrage', 'flat_per_period')),
    rate_bps            integer NOT NULL DEFAULT 0 CHECK (rate_bps >= 0),
    flat_amount_minor   bigint NOT NULL DEFAULT 0,
    -- Which members the policy selects. For a demurrage the balance itself
    -- decides: a member who is not in credit is not charged.
    applies_to          text NOT NULL DEFAULT 'all'
                        CHECK (applies_to IN ('all', 'positive_only')),
    -- How a charge that is not a whole number of minor units is resolved.
    -- 'down' never charges a member more than the exact percentage.
    -- 'up'   rounds up; the surplus is reported as dust on the charge run.
    rounding            text NOT NULL DEFAULT 'down'
                        CHECK (rounding IN ('down', 'up')),
    active_from         date,
    active_to           date,
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (community_id, name)
);

-- One execution of a policy over a period.
CREATE TABLE charge_run (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    period_id           uuid NOT NULL REFERENCES period(id) ON DELETE RESTRICT,
    policy_id           uuid NOT NULL REFERENCES charge_policy(id) ON DELETE RESTRICT,
    run_at              timestamptz NOT NULL DEFAULT now(),
    status              text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'applied', 'failed', 'reverted')),
    total_minor         bigint NOT NULL DEFAULT 0,
    -- Fractional remainder carried forward, in units of 1/10000 of a minor
    -- unit. The legacy CHARGEFRACT column, given a proper home.
    dust_numerator      integer NOT NULL DEFAULT 0,
    members_charged     integer NOT NULL DEFAULT 0,
    created_by          text
);

CREATE INDEX charge_run_period_idx ON charge_run (period_id);

CREATE TABLE charge_run_item (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    charge_run_id       uuid NOT NULL REFERENCES charge_run(id) ON DELETE RESTRICT,
    membership_id       uuid NOT NULL REFERENCES membership(id) ON DELETE RESTRICT,
    base_balance_minor  bigint NOT NULL,
    amount_minor        bigint NOT NULL,
    dust_numerator      integer NOT NULL DEFAULT 0,
    payment_id          uuid REFERENCES payment(id) ON DELETE RESTRICT,
    UNIQUE (charge_run_id, membership_id)
);

-- ---------------------------------------------------------------------
-- Period balance snapshot. Legacy: OBALANCE/OTURNOVER/ORATIO/OTRANSACT/
-- CBALANCE/CTURNOVER/CRATIO/CTRANSACT, which crammed an opening and a
-- closing snapshot into one live row.
-- ---------------------------------------------------------------------
CREATE TABLE period_balance (
    period_id               uuid NOT NULL REFERENCES period(id) ON DELETE RESTRICT,
    membership_id           uuid NOT NULL REFERENCES membership(id) ON DELETE RESTRICT,
    opening_balance_minor   bigint NOT NULL DEFAULT 0,
    opening_turnover_minor  bigint NOT NULL DEFAULT 0,
    closing_balance_minor   bigint NOT NULL DEFAULT 0,
    closing_turnover_minor  bigint NOT NULL DEFAULT 0,
    transaction_count       integer NOT NULL DEFAULT 0,
    -- Legacy ORATIO / CRATIO: balance relative to turnover, used to judge
    -- whether an account is trading enough to cover its balance.
    balance_to_turnover_bp  integer,
    PRIMARY KEY (period_id, membership_id)
);

-- ---------------------------------------------------------------------
-- Bulletin board. Legacy NOTICES + CATEGORY.
-- ---------------------------------------------------------------------
CREATE TABLE listing_category (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    name                text NOT NULL,
    slug                text NOT NULL,
    sort_order          integer NOT NULL DEFAULT 0,
    UNIQUE (community_id, slug)
);

CREATE TABLE listing (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    author_id           uuid NOT NULL REFERENCES member(id) ON DELETE RESTRICT,
    category_id         uuid REFERENCES listing_category(id) ON DELETE SET NULL,
    kind                text NOT NULL CHECK (kind IN ('offer', 'request')),
    title               text NOT NULL,
    body                text NOT NULL DEFAULT '',
    published_on        date NOT NULL DEFAULT CURRENT_DATE,
    expires_on          date,
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'archived', 'expired')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX listing_board_idx ON listing (community_id, status, kind, published_on DESC);
CREATE INDEX listing_expiry_idx ON listing (expires_on) WHERE status = 'active';

CREATE TABLE announcement (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    community_id        uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    title               text NOT NULL,
    body                text NOT NULL DEFAULT '',
    published_on        date NOT NULL DEFAULT CURRENT_DATE,
    author_id           uuid REFERENCES member(id) ON DELETE SET NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Audit log. The legacy system had none: corrections were invisible and
-- unattributable.
-- ---------------------------------------------------------------------
CREATE TABLE audit_event (
    id              bigserial PRIMARY KEY,
    community_id    uuid REFERENCES community(id) ON DELETE RESTRICT,
    actor           text,
    action          text NOT NULL,
    object_type     text NOT NULL,
    object_id       text,
    before          jsonb,
    after           jsonb,
    at              timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX audit_event_object_idx ON audit_event (object_type, object_id, at DESC);
CREATE INDEX audit_event_community_idx ON audit_event (community_id, at DESC);

-- ---------------------------------------------------------------------
-- Idempotency ledger for client retries (the PWA outbox).
-- ---------------------------------------------------------------------
CREATE TABLE idempotency_record (
    key             text NOT NULL,
    community_id    uuid NOT NULL REFERENCES community(id) ON DELETE RESTRICT,
    endpoint        text NOT NULL,
    request_hash    text NOT NULL,
    response_code   integer,
    response_body   jsonb,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (community_id, key)
);
