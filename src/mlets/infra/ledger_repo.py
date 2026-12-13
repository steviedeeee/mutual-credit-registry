"""Ledger persistence.

This is the only place that writes to the ledger tables. It exists to show
that the domain rules in :mod:`mlets.domain.ledger` map cleanly onto
transactional SQL — and to give us a working ledger before a web framework
is chosen.

Note what is *not* here: no balance counter is ever updated. Balances are a
view over ``payment_line``. That removes the entire class of "the counter
disagrees with the journal" bugs the legacy system was prone to.
"""

from __future__ import annotations

import uuid
from datetime import date

import psycopg

from ..domain.errors import (
    AccountInactiveError,
    DuplicatePaymentError,
    NotFoundError,
    UnknownAccountError,
    ValidationError,
)
from ..domain.ledger import build_payment, build_reversal, same_id, validate_payment
from ..domain.models import (
    ADMINISTRATION_ACCOUNT_NAME,
    AccountBalance,
    Acknowledgement,
    AcknowledgementOutcome,
    ChargeKind,
    ChargePolicy,
    Community,
    LedgerAccount,
    Member,
    Membership,
    MembershipStatus,
    Payment,
    PaymentKind,
    PaymentLine,
    PaymentStatus,
    Period,
)
from ..domain.money import Money


class LedgerRepository:
    """Read/write access to the ledger."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    # ------------------------------------------------------------------
    # Reference data
    # ------------------------------------------------------------------

    def create_community(
        self,
        *,
        slug: str,
        name: str,
        unit_name: str,
        decimal_scale: int = 2,
        balance_visibility: str = "community",
    ) -> Community:
        # The internal currency is pegged 1:1 to the national currency, which
        # uses 2 decimals. The display and the charge arithmetic both assume
        # it, so a different scale is refused rather than silently mishandled.
        if decimal_scale != 2:
            raise ValidationError(
                "the internal currency is pegged 1:1 to the national currency, "
                "which uses 2 decimals"
            )

        row = self.conn.execute(
            """
            INSERT INTO community (slug, name, unit_name, decimal_scale, balance_visibility)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING *
            """,
            (slug, name, unit_name, decimal_scale, balance_visibility),
        ).fetchone()

        # Every community has its own account: Administration Account #1.
        account = self.create_system_account(row["id"], ADMINISTRATION_ACCOUNT_NAME)
        self.conn.execute(
            "UPDATE community SET administration_account_id = %s WHERE id = %s",
            (account.id, row["id"]),
        )

        return Community(
            id=row["id"],
            slug=row["slug"],
            name=row["name"],
            unit_name=row["unit_name"],
            decimal_scale=row["decimal_scale"],
            status=row["status"],
            balance_visibility=row["balance_visibility"],
            contact_name=row["contact_name"],
            contact_email=row["contact_email"],
            contact_phone=row["contact_phone"],
            address_line1=row["address_line1"],
            address_line2=row["address_line2"],
            town=row["town"],
            postcode=row["postcode"],
            region=row["region"],
            transaction_fee_kind=row["transaction_fee_kind"],
            transaction_fee_rate_bps=row["transaction_fee_rate_bps"],
            transaction_fee_payer_share_bps=row["transaction_fee_payer_share_bps"],
            transaction_fee_receiver_share_bps=row[
                "transaction_fee_receiver_share_bps"
            ],
            administration_account_id=account.id,
        )

    def get_community(self, community_id: str) -> Community:
        row = self.conn.execute(
            "SELECT * FROM community WHERE id = %s", (community_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"community {community_id} does not exist")
        return Community(
            id=row["id"],
            slug=row["slug"],
            name=row["name"],
            unit_name=row["unit_name"],
            decimal_scale=row["decimal_scale"],
            status=row["status"],
            balance_visibility=row["balance_visibility"],
            contact_name=row["contact_name"],
            contact_email=row["contact_email"],
            contact_phone=row["contact_phone"],
            address_line1=row["address_line1"],
            address_line2=row["address_line2"],
            town=row["town"],
            postcode=row["postcode"],
            region=row["region"],
            transaction_fee_kind=row["transaction_fee_kind"],
            transaction_fee_rate_bps=row["transaction_fee_rate_bps"],
            transaction_fee_payer_share_bps=row["transaction_fee_payer_share_bps"],
            transaction_fee_receiver_share_bps=row[
                "transaction_fee_receiver_share_bps"
            ],
            administration_account_id=row["administration_account_id"],
            monthly_flat_fee_policy_id=row["monthly_flat_fee_policy_id"],
            monthly_charge_policy_id=row["monthly_charge_policy_id"],
        )

    def update_community_settings(
        self,
        community_id: str,
        *,
        name: str,
        unit_name: str,
        contact_name: str | None,
        contact_email: str | None,
        contact_phone: str | None,
        address_line1: str | None,
        address_line2: str | None,
        town: str | None,
        postcode: str | None,
        region: str | None,
        transaction_fee_kind: str,
        transaction_fee_rate_bps: int,
        transaction_fee_payer_share_bps: int,
        transaction_fee_receiver_share_bps: int,
        monthly_charge_policy_id: str | None = None,
        monthly_flat_fee_policy_id: str | None = None,
    ) -> Community:
        """Update the administration settings on the community row.

        The fee shape is checked here as well as in the form and the database:
        a settings write should never be the reason a bad policy is stored.
        """
        if transaction_fee_kind not in {"none", "percent"}:
            raise ValidationError(
                f"unknown transaction fee kind {transaction_fee_kind!r}"
            )
        if transaction_fee_payer_share_bps + transaction_fee_receiver_share_bps != 10_000:
            raise ValidationError(
                "the payer and receiver shares must add up to 100%"
            )
        if transaction_fee_rate_bps < 0:
            raise ValidationError("a transaction fee cannot be negative")

        for policy_id, kind, label in (
            (monthly_charge_policy_id, "demurrage", "monthly demurrage"),
            (monthly_flat_fee_policy_id, "flat_per_period", "monthly flat fee"),
        ):
            if policy_id is None:
                continue
            policy = self.conn.execute(
                "SELECT community_id, kind, is_active FROM charge_policy WHERE id = %s",
                (policy_id,),
            ).fetchone()
            if policy is None or not same_id(policy["community_id"], community_id):
                raise ValidationError(f"the {label} policy must belong to this community")
            if policy["kind"] != kind:
                raise ValidationError(f"the {label} policy must be a {kind} policy")
            if not policy["is_active"]:
                raise ValidationError(f"the {label} policy must be active")

        self.conn.execute(
            """
            UPDATE community
               SET monthly_charge_policy_id = %s,
                   monthly_flat_fee_policy_id = %s,
                   name = %s,
                   unit_name = %s,
                   contact_name = %s,
                   contact_email = %s,
                   contact_phone = %s,
                   address_line1 = %s,
                   address_line2 = %s,
                   town = %s,
                   postcode = %s,
                   region = %s,
                   transaction_fee_kind = %s,
                   transaction_fee_rate_bps = %s,
                   transaction_fee_payer_share_bps = %s,
                   transaction_fee_receiver_share_bps = %s,
                   updated_at = now()
             WHERE id = %s
            """,
            (
                monthly_charge_policy_id,
                monthly_flat_fee_policy_id,
                name,
                unit_name,
                contact_name,
                contact_email,
                contact_phone,
                address_line1,
                address_line2,
                town,
                postcode,
                region,
                transaction_fee_kind,
                transaction_fee_rate_bps,
                transaction_fee_payer_share_bps,
                transaction_fee_receiver_share_bps,
                community_id,
            ),
        )
        return self.get_community(community_id)

    def create_member(
        self,
        *,
        member_number: str,
        first_name: str = "",
        last_name: str = "",
        email: str | None = None,
        phone: str | None = None,
        joined_on: date | None = None,
        status: str = "active",
    ) -> Member:
        row = self.conn.execute(
            """
            INSERT INTO member (member_number, first_name, last_name, email, phone,
                                joined_on, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (member_number, first_name, last_name, email, phone, joined_on, status),
        ).fetchone()
        return Member(
            id=row["id"],
            member_number=row["member_number"],
            first_name=row["first_name"],
            last_name=row["last_name"],
            display_name=row["display_name"],
            email=row["email"],
            phone=row["phone"],
            alt_phone=row["alt_phone"],
            address_line1=row["address_line1"],
            address_line2=row["address_line2"],
            town=row["town"],
            postcode=row["postcode"],
            region=row["region"],
            photo_url=row["photo_url"],
            status=row["status"],
            joined_on=row["joined_on"],
        )

    def create_system_account(
        self, community_id: str, name: str
    ) -> LedgerAccount:
        row = self.conn.execute(
            """
            INSERT INTO ledger_account (community_id, kind, name)
            VALUES (%s, 'system', %s)
            RETURNING *
            """,
            (community_id, name),
        ).fetchone()
        return LedgerAccount(
            id=row["id"],
            community_id=row["community_id"],
            kind=row["kind"],
            name=row["name"],
            membership_id=row["membership_id"],
            is_active=row["is_active"],
        )

    def get_or_create_system_account(
        self, community_id: str, name: str
    ) -> LedgerAccount:
        """Fetch a named community account, creating it if it is missing."""
        row = self.conn.execute(
            "SELECT * FROM ledger_account WHERE community_id = %s AND name = %s "
            "AND kind = 'system'",
            (community_id, name),
        ).fetchone()
        if row is not None:
            return LedgerAccount(
                id=row["id"],
                community_id=row["community_id"],
                kind=row["kind"],
                name=row["name"],
                membership_id=row["membership_id"],
                is_active=row["is_active"],
            )
        return self.create_system_account(community_id, name)

    def administration_account(self, community_id: str) -> LedgerAccount:
        """The community's own account: Administration Account #1.

        This is where internal currency fees are credited. It is reached
        through the community's reference to it rather than by name, so that
        renaming the account in the admin cannot leave the charge run
        creating a second one.
        """
        row = self.conn.execute(
            "SELECT a.* FROM community c "
            "JOIN ledger_account a ON a.id = c.administration_account_id "
            "WHERE c.id = %s",
            (community_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"community {community_id} has no administration account")
        return LedgerAccount(
            id=row["id"],
            community_id=row["community_id"],
            kind=row["kind"],
            name=row["name"],
            membership_id=row["membership_id"],
            is_active=row["is_active"],
        )

    def memberships(self, community_id: str) -> list[Membership]:
        """Every membership in a community, with its ledger account."""
        rows = self.conn.execute(
            """
            SELECT * FROM membership WHERE community_id = %s
             ORDER BY member_number
            """,
            (community_id,),
        ).fetchall()
        return [
            Membership(
                id=r["id"],
                community_id=r["community_id"],
                member_id=r["member_id"],
                member_number=r["member_number"],
                account_id=r["account_id"],
                status=MembershipStatus(r["status"]),
                charges_apply=r["charges_apply"],
                opened_on=r["opened_on"],
                closed_on=r["closed_on"],
                expires_on=r["expires_on"],
                role=r["role"],
            )
            for r in rows
        ]

    def get_period(self, period_id: str) -> Period:
        row = self.conn.execute(
            "SELECT * FROM period WHERE id = %s", (period_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"period {period_id} does not exist")
        return Period(
            id=row["id"],
            community_id=row["community_id"],
            label=row["label"],
            opens_on=row["opens_on"],
            closes_on=row["closes_on"],
            status=row["status"],
            closed_at=row["closed_at"].isoformat() if row["closed_at"] else None,
            closed_by=row["closed_by"],
        )

    def periods(self, community_id: str) -> list[Period]:
        rows = self.conn.execute(
            "SELECT * FROM period WHERE community_id = %s ORDER BY opens_on DESC",
            (community_id,),
        ).fetchall()
        return [
            Period(
                id=r["id"],
                community_id=r["community_id"],
                label=r["label"],
                opens_on=r["opens_on"],
                closes_on=r["closes_on"],
                status=r["status"],
                closed_at=r["closed_at"].isoformat() if r["closed_at"] else None,
                closed_by=r["closed_by"],
            )
            for r in rows
        ]

    def create_charge_policy(
        self,
        *,
        community_id: str,
        name: str,
        kind: ChargeKind,
        rate_bps: int = 0,
        flat_amount_minor: int = 0,
        applies_to: str = "all",
        rounding: str = "down",
    ) -> ChargePolicy:
        row = self.conn.execute(
            """
            INSERT INTO charge_policy (community_id, name, kind, rate_bps,
                                       flat_amount_minor, applies_to, rounding)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                community_id,
                name,
                kind.value,
                rate_bps,
                flat_amount_minor,
                applies_to,
                rounding,
            ),
        ).fetchone()
        scale = self._scale_for_community(community_id)
        return ChargePolicy(
            id=row["id"],
            community_id=row["community_id"],
            name=row["name"],
            kind=ChargeKind(row["kind"]),
            rate_bps=row["rate_bps"],
            flat_amount=Money(row["flat_amount_minor"], scale)
            if row["flat_amount_minor"]
            else None,
            applies_to=row["applies_to"],
            is_active=row["is_active"],
            rounding=row["rounding"],
        )

    def get_charge_policy(self, policy_id: str) -> ChargePolicy:
        row = self.conn.execute(
            "SELECT * FROM charge_policy WHERE id = %s", (policy_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"charge policy {policy_id} does not exist")
        scale = self._scale_for_community(row["community_id"])
        return ChargePolicy(
            id=row["id"],
            community_id=row["community_id"],
            name=row["name"],
            kind=ChargeKind(row["kind"]),
            rate_bps=row["rate_bps"],
            flat_amount=Money(row["flat_amount_minor"], scale)
            if row["flat_amount_minor"]
            else None,
            applies_to=row["applies_to"],
            is_active=row["is_active"],
            rounding=row["rounding"],
        )

    def get_charge_policy_by_name(self, community_id: str, name: str) -> ChargePolicy:
        """Look a policy up by the name the community knows it by."""
        row = self.conn.execute(
            "SELECT id FROM charge_policy WHERE community_id = %s AND name = %s",
            (community_id, name),
        ).fetchone()
        if row is None:
            raise NotFoundError(
                f"no charge policy called {name!r} in this community"
            )
        return self.get_charge_policy(row["id"])

    def create_membership(
        self,
        *,
        community_id: str,
        member_id: str,
        member_number: str,
        account_name: str | None = None,
        charges_apply: bool = True,
        opened_on: date | None = None,
        role: str = "member",
    ) -> Membership:
        """Create a membership and its ledger account together.

        The two tables reference each other. Both keys are generated here so
        the membership can be inserted first: its FK to the account is
        deferred to COMMIT, and the account row satisfies the
        "a member account always has a membership" check immediately.
        """
        if role not in {"member", "recorder", "accountant", "trustee", "administrator"}:
            raise ValidationError(f"unknown membership role {role!r}")
        membership_id = str(uuid.uuid4())
        account_id = str(uuid.uuid4())

        membership_row = self.conn.execute(
            """
            INSERT INTO membership (id, community_id, member_id, member_number,
                                    account_id, charges_apply, opened_on, role)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                membership_id,
                community_id,
                member_id,
                member_number,
                account_id,
                charges_apply,
                opened_on or date.today(),
                role,
            ),
        ).fetchone()

        self.conn.execute(
            """
            INSERT INTO ledger_account (id, community_id, kind, name, membership_id)
            VALUES (%s, %s, 'member', %s, %s)
            """,
            (account_id, community_id, account_name or member_number, membership_id),
        )

        return Membership(
            id=membership_row["id"],
            community_id=membership_row["community_id"],
            member_id=membership_row["member_id"],
            member_number=membership_row["member_number"],
            account_id=membership_row["account_id"],
            status=MembershipStatus(membership_row["status"]),
            charges_apply=membership_row["charges_apply"],
            opened_on=membership_row["opened_on"],
            closed_on=membership_row["closed_on"],
            expires_on=membership_row["expires_on"],
            role=membership_row["role"],
        )

    # ------------------------------------------------------------------
    # Accounts and balances
    # ------------------------------------------------------------------

    def account_community(self, account_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT community_id FROM ledger_account WHERE id = %s", (account_id,)
        ).fetchone()
        return row["community_id"] if row else None

    def account_is_active(self, account_id: str) -> bool:
        row = self.conn.execute(
            "SELECT is_active FROM ledger_account WHERE id = %s", (account_id,)
        ).fetchone()
        if row is None:
            raise UnknownAccountError(f"account {account_id} does not exist")
        return row["is_active"]

    def balances(self, community_id: str) -> list[AccountBalance]:
        rows = self.conn.execute(
            """
            SELECT b.*, c.decimal_scale
              FROM account_balance b
              JOIN community c ON c.id = b.community_id
             WHERE b.community_id = %s
             ORDER BY b.kind, b.name
            """,
            (community_id,),
        ).fetchall()
        return [
            AccountBalance(
                account_id=r["account_id"],
                community_id=r["community_id"],
                kind=r["kind"],
                name=r["name"],
                membership_id=r["membership_id"],
                balance=Money(r["balance_minor"], r["decimal_scale"]),
                turnover=Money(r["turnover_minor"], r["decimal_scale"]),
                transaction_count=r["transaction_count"],
            )
            for r in rows
        ]

    def account_balance(self, account_id: str) -> AccountBalance:
        rows = self.conn.execute(
            """
            SELECT b.*, c.decimal_scale
              FROM account_balance b
              JOIN community c ON c.id = b.community_id
             WHERE b.account_id = %s
            """,
            (account_id,),
        ).fetchall()
        if not rows:
            raise UnknownAccountError(f"account {account_id} does not exist")
        r = rows[0]
        return AccountBalance(
            account_id=r["account_id"],
            community_id=r["community_id"],
            kind=r["kind"],
            name=r["name"],
            membership_id=r["membership_id"],
            balance=Money(r["balance_minor"], r["decimal_scale"]),
            turnover=Money(r["turnover_minor"], r["decimal_scale"]),
            transaction_count=r["transaction_count"],
        )

    def community_net_minor(self, community_id: str) -> int:
        """The 'System Analysis' number. Must always be zero."""
        row = self.conn.execute(
            "SELECT net_minor FROM community_balance_check WHERE community_id = %s",
            (community_id,),
        ).fetchone()
        return int(row["net_minor"]) if row else 0

    # ------------------------------------------------------------------
    # Postings
    # ------------------------------------------------------------------

    def post_payment(
        self,
        *,
        community_id: str,
        value_date: date,
        lines: tuple[PaymentLine, ...],
        description: str = "",
        kind: PaymentKind = PaymentKind.TRADE,
        idempotency_key: str | None = None,
        reverses_id: str | None = None,
        source: str = "manual",
        created_by: str | None = None,
    ) -> Payment:
        """Write a payment and its lines.

        The caller is responsible for the surrounding transaction; see
        :meth:`mlets.infra.db.Database.transaction`. The deferred constraint
        trigger checks the balance at COMMIT, so an unbalanced payment
        raises from the transaction exit, not from this method.
        """
        line_communities = {
            line.account_id: self.account_community(line.account_id) for line in lines
        }
        for line in lines:
            if not self.account_is_active(line.account_id):
                raise AccountInactiveError(f"account {line.account_id} is not active")

        payment = build_payment(
            community_id=community_id,
            value_date=value_date,
            lines=lines,
            description=description,
            kind=kind,
            idempotency_key=idempotency_key,
            reverses_id=reverses_id,
            source=source,
            created_by=created_by,
            line_communities=line_communities,
        )

        try:
            row = self.conn.execute(
                """
                INSERT INTO payment (community_id, value_date, description, kind,
                                     status, idempotency_key, reverses_id, source,
                                     created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    community_id,
                    value_date,
                    description,
                    kind.value,
                    payment.status.value,
                    idempotency_key,
                    reverses_id,
                    source,
                    created_by,
                ),
            ).fetchone()
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicatePaymentError(
                f"idempotency key {idempotency_key!r} has already been used"
            ) from exc

        for line in lines:
            self.conn.execute(
                """
                INSERT INTO payment_line (payment_id, account_id, amount_minor, memo)
                VALUES (%s, %s, %s, %s)
                """,
                (row["id"], line.account_id, line.amount.minor, line.memo),
            )

        self.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type,
                                     object_id, after)
            VALUES (%s, %s, 'payment.posted', 'payment', %s, %s)
            """,
            (
                community_id,
                created_by,
                row["id"],
                psycopg.types.json.Jsonb(
                    {
                        "description": description,
                        "kind": kind.value,
                        "value_date": str(value_date),
                        "total_minor": sum(line.amount.minor for line in lines),
                    }
                ),
            ),
        )

        return Payment(
            id=row["id"],
            community_id=row["community_id"],
            value_date=row["value_date"],
            lines=lines,
            description=row["description"],
            kind=PaymentKind(row["kind"]),
            status=PaymentStatus(row["status"]),
            idempotency_key=row["idempotency_key"],
            source=row["source"],
            created_by=row["created_by"],
            posted_at=row["posted_at"].isoformat(),
        )

    def get_payment(self, payment_id: str) -> Payment:
        row = self.conn.execute(
            "SELECT * FROM payment WHERE id = %s", (payment_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"payment {payment_id} does not exist")
        line_rows = self.conn.execute(
            "SELECT * FROM payment_line WHERE payment_id = %s ORDER BY id",
            (payment_id,),
        ).fetchall()
        scale = self._scale_for_community(row["community_id"])
        lines = tuple(
            PaymentLine(
                account_id=lr["account_id"],
                amount=Money(lr["amount_minor"], scale),
                memo=lr["memo"],
            )
            for lr in line_rows
        )
        return Payment(
            id=row["id"],
            community_id=row["community_id"],
            value_date=row["value_date"],
            lines=lines,
            description=row["description"],
            kind=PaymentKind(row["kind"]),
            status=PaymentStatus(row["status"]),
            idempotency_key=row["idempotency_key"],
            reverses_id=row["reverses_id"],
            source=row["source"],
            created_by=row["created_by"],
            posted_at=row["posted_at"].isoformat(),
            trustee_requested=row["trustee_requested"],
            trustee_requested_at=(
                row["trustee_requested_at"].isoformat()
                if row["trustee_requested_at"]
                else None
            ),
            trustee_requested_by=row["trustee_requested_by"],
            trustee_request_note=row["trustee_request_note"],
        )

    def reverse_payment(
        self,
        payment_id: str,
        *,
        value_date: date | None = None,
        description: str | None = None,
        created_by: str | None = None,
    ) -> Payment:
        """Post the payment that undoes ``payment_id``.

        Nothing is deleted: the original stays, marked reversed, and the
        reversal points back at it.
        """
        original = self.get_payment(payment_id)
        reversal = build_reversal(
            original,
            community_id=original.community_id,
            value_date=value_date,
            description=description,
            created_by=created_by,
        )
        posted = self.post_payment(
            community_id=reversal.community_id,
            value_date=reversal.value_date,
            lines=reversal.lines,
            description=reversal.description,
            kind=reversal.kind,
            reverses_id=reversal.reverses_id,
            source=reversal.source,
            created_by=created_by,
        )
        self.conn.execute(
            "UPDATE payment SET status = 'reversed' WHERE id = %s", (payment_id,)
        )
        return posted

    def set_trustee_request(
        self,
        payment_id: str,
        *,
        requested: bool,
        actor: str,
        note: str = "",
    ) -> Payment:
        """Set or clear the clause 13 trustee request on a payment.

        The flag records that repayment is sought at the trustee's direction.
        It is not a separate request record: the payment carries it, and the
        change is written to the audit log with the actor.
        """
        payment = self.get_payment(payment_id)
        self.conn.execute(
            """
            UPDATE payment
               SET trustee_requested = %s,
                   trustee_requested_at = CASE WHEN %s THEN now() ELSE NULL END,
                   trustee_requested_by = CASE WHEN %s THEN %s ELSE NULL END,
                   trustee_request_note = %s
             WHERE id = %s
            """,
            (
                requested,
                requested,
                requested,
                actor,
                note if requested else "",
                payment_id,
            ),
        )
        self.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type,
                                     object_id, after)
            VALUES (%s, %s, %s, 'payment', %s, %s)
            """,
            (
                payment.community_id,
                actor,
                "payment.trustee_requested"
                if requested
                else "payment.trustee_request_cleared",
                payment_id,
                psycopg.types.json.Jsonb(
                    {"requested": requested, "note": note if requested else ""}
                ),
            ),
        )
        return self.get_payment(payment_id)

    def acknowledge_payment(
        self,
        payment_id: str,
        *,
        acknowledged_by: str | None,
        outcome: AcknowledgementOutcome,
        method: str = "online",
        note: str = "",
        actor: str | None = None,
    ) -> Acknowledgement:
        """Record the payee's response to a payment.

        ``acknowledged_by`` is the payee, not necessarily the person operating
        the software: in the back office a recorder acts on the payee's behalf.
        ``actor`` is the user who performed the action, and is what the audit
        log records.
        """
        payment = self.get_payment(payment_id)
        if payment.status is not PaymentStatus.RECORDED:
            raise ValidationError(
                f"payment {payment_id} is {payment.status.value} "
                "and cannot be acknowledged"
            )

        try:
            row = self.conn.execute(
                """
                INSERT INTO acknowledgement (payment_id, acknowledged_by, method,
                                             outcome, note)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING *
                """,
                (payment_id, acknowledged_by, method, outcome.value, note),
            ).fetchone()
        except psycopg.errors.UniqueViolation as exc:
            raise ValidationError(
                f"payment {payment_id} has already been acknowledged"
            ) from exc

        new_status = (
            PaymentStatus.ACKNOWLEDGED
            if outcome is AcknowledgementOutcome.ACKNOWLEDGED
            else PaymentStatus.DISPUTED
        )
        self.conn.execute(
            "UPDATE payment SET status = %s WHERE id = %s", (new_status.value, payment_id)
        )
        self.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type, object_id, after)
            VALUES (%s, %s, 'payment.acknowledged', 'payment', %s, %s)
            """,
            (
                payment.community_id,
                actor or acknowledged_by,
                payment_id,
                psycopg.types.json.Jsonb(
                    {
                        "outcome": outcome.value,
                        "method": method,
                        "payee": str(acknowledged_by) if acknowledged_by else None,
                    }
                ),
            ),
        )
        return Acknowledgement(
            id=row["id"],
            payment_id=row["payment_id"],
            acknowledged_by=row["acknowledged_by"],
            acknowledged_at=row["acknowledged_at"].isoformat(),
            method=row["method"],
            outcome=AcknowledgementOutcome(row["outcome"]),
            note=row["note"],
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _scale_for_community(self, community_id: str) -> int:
        row = self.conn.execute(
            "SELECT decimal_scale FROM community WHERE id = %s", (community_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError(f"community {community_id} does not exist")
        return row["decimal_scale"]

    def assert_balanced(self, lines: tuple[PaymentLine, ...], community_id: str) -> None:
        validate_payment(lines, community_id=community_id)
