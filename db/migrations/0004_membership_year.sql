-- The membership year is the calendar year and expires on 31 December.
-- A member who joins in December gets the following 31 December, so a
-- December join is never given a membership of only a few days. The joining
-- fee is pro-rated outside this program.
--
-- expires_on is derived from opened_on when it is not supplied, so a row
-- inserted by any path — the repository, the admin, a script — always has a
-- sensible expiry. An administrator may set it explicitly to renew a
-- membership.

ALTER TABLE membership
    ADD COLUMN IF NOT EXISTS expires_on date;

CREATE OR REPLACE FUNCTION membership_set_expires_on() RETURNS trigger AS $$
DECLARE
    start_date date;
    expiry     date;
BEGIN
    IF NEW.expires_on IS NULL THEN
        start_date := COALESCE(NEW.opened_on, CURRENT_DATE);
        expiry := make_date(
            EXTRACT(YEAR FROM start_date)::int
                + CASE WHEN EXTRACT(MONTH FROM start_date) = 12 THEN 1 ELSE 0 END,
            12, 31);
        NEW.expires_on := expiry;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS membership_expiry ON membership;
CREATE TRIGGER membership_expiry
    BEFORE INSERT OR UPDATE OF opened_on, expires_on ON membership
    FOR EACH ROW EXECUTE FUNCTION membership_set_expires_on();

-- Existing memberships get the same rule applied to the date they opened.
UPDATE membership
   SET expires_on = make_date(
           EXTRACT(YEAR FROM COALESCE(opened_on, CURRENT_DATE))::int
               + CASE WHEN EXTRACT(MONTH FROM COALESCE(opened_on, CURRENT_DATE)) = 12
                      THEN 1 ELSE 0 END,
           12, 31)
 WHERE expires_on IS NULL;

CREATE INDEX IF NOT EXISTS membership_expiry_idx
    ON membership (community_id, expires_on)
    WHERE status = 'active';
