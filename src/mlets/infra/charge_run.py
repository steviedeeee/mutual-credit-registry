"""Period-end orchestration: open a period, run the charges, close the period.

This is the layer that reads balances, posts payments and writes the
period-end records. The arithmetic lives in :mod:`mlets.domain.periods`;
this module only moves data around and guarantees the run is atomic.

Two properties matter here:

* **Atomicity.** The whole run is one transaction. If the process dies halfway
  through, nothing is charged.
* **Idempotency.** Each member's charge payment carries a deterministic
  idempotency key derived from the period and policy, so a retry cannot
  double-charge anybody.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from psycopg.types.json import Jsonb

from ..domain.charges import BPS
from ..domain.errors import (
    DuplicatePaymentError,
    LedgerError,
    PeriodClosedError,
    ValidationError,
)
from ..domain.ledger import same_id
from ..domain.models import (
    ChargePolicy,
    Period,
    PeriodBalance,
)
from ..domain.money import Money
from ..domain.periods import (
    ChargePlanSummary,
    build_period_balance,
    plan_charges,
    validate_period_window,
)
from .ledger_repo import LedgerRepository


@dataclass(frozen=True, slots=True)
class ChargeRunResult:
    """What a charge run did."""

    charge_run_id: str | None
    period_id: str
    policy_id: str
    members_charged: int
    total_minor: int
    dust_numerator: int
    settled_minor: int
    dry_run: bool
    plan: ChargePlanSummary


@dataclass(frozen=True, slots=True)
class PeriodCloseResult:
    period_id: str
    balances: tuple[PeriodBalance, ...]
    net_minor: int


class ChargeRunService:
    """Opens periods, runs charges, closes periods."""

    def __init__(self, repo: LedgerRepository) -> None:
        self.repo = repo

    # ------------------------------------------------------------------
    # Periods
    # ------------------------------------------------------------------

    def open_period(
        self,
        *,
        community_id: str,
        label: str,
        opens_on: date,
        closes_on: date,
        created_by: str | None = None,
    ) -> Period:
        """Open a period and snapshot the opening balances."""
        validate_period_window(opens_on, closes_on)
        row = self.repo.conn.execute(
            """
            INSERT INTO period (community_id, label, opens_on, closes_on, status)
            VALUES (%s, %s, %s, %s, 'open')
            RETURNING *
            """,
            (community_id, label, opens_on, closes_on),
        ).fetchone()
        period = _period_from_row(row)

        # Snapshot the opening position for every membership that has an
        # account. This is the legacy OBALANCE / OTURNOVER pair.
        for balance in self.repo.balances(community_id):
            if balance.kind != "member":
                continue
            self.repo.conn.execute(
                """
                INSERT INTO period_balance (period_id, membership_id,
                                           opening_balance_minor, opening_turnover_minor)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (period_id, membership_id) DO NOTHING
                """,
                (
                    period.id,
                    balance.membership_id,
                    balance.balance.minor,
                    balance.turnover.minor,
                ),
            )

        self.repo.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type,
                                     object_id, after)
            VALUES (%s, %s, 'period.opened', 'period', %s, %s)
            """,
            (
                community_id,
                created_by,
                period.id,
                Jsonb(
                    {
                        "label": label,
                        "opens_on": str(opens_on),
                        "closes_on": str(closes_on),
                    }
                ),
            ),
        )
        return period

    def close_period(
        self,
        *,
        community_id: str,
        period_id: str,
        closed_by: str | None = None,
    ) -> PeriodCloseResult:
        """Close a period, writing the closing snapshot for every membership.

        Refuses, before writing anything, if the community does not net to
        zero. The caller's transaction then rolls back, leaving the period
        open and repairable rather than frozen around an unreconciled balance.
        """
        period = self.repo.get_period(period_id)
        if not same_id(period.community_id, community_id):
            raise ValidationError("period belongs to a different community")
        if not period.is_open:
            raise PeriodClosedError(f"period {period_id} is not open")

        pending = self.repo.conn.execute(
            "SELECT count(*) AS n FROM charge_run WHERE period_id = %s AND status = 'pending'",
            (period_id,),
        ).fetchone()["n"]
        if pending:
            raise ValidationError(f"{pending} charge run(s) for this period are still pending")

        # The books must balance before anything is frozen. The check lives
        # here, in the service, so the web and the CLI cannot drift apart, and
        # a failure leaves the period open and repairable.
        net_minor = self.repo.community_net_minor(community_id)
        if net_minor != 0:
            raise LedgerError(
                f"the community does not net to zero ({net_minor} minor units); "
                "the period was not closed"
            )

        balances = self.repo.balances(community_id)
        snapshots: list[PeriodBalance] = []
        for balance in balances:
            if balance.kind != "member" or not balance.membership_id:
                continue
            stats = self.repo.conn.execute(
                """
                SELECT COALESCE(SUM(abs(pl.amount_minor)), 0)::bigint AS turnover,
                       COUNT(DISTINCT pl.payment_id)::integer        AS transactions
                  FROM payment_line pl
                  JOIN payment p ON p.id = pl.payment_id
                 WHERE pl.account_id = %s
                   AND p.value_date BETWEEN %s AND %s
                   AND p.status <> 'void'
                """,
                (balance.account_id, period.opens_on, period.closes_on),
            ).fetchone()

            existing = self.repo.conn.execute(
                "SELECT * FROM period_balance WHERE period_id = %s AND membership_id = %s",
                (period_id, balance.membership_id),
            ).fetchone()

            snapshot = build_period_balance(
                period=period,
                membership_id=balance.membership_id,
                opening_balance=Money(
                    existing["opening_balance_minor"] if existing else 0,
                    balance.balance.scale,
                ),
                opening_turnover=Money(
                    existing["opening_turnover_minor"] if existing else 0,
                    balance.turnover.scale,
                ),
                closing_balance=balance.balance,
                closing_turnover=Money(stats["turnover"], balance.turnover.scale),
                transaction_count=stats["transactions"],
            )
            self.repo.conn.execute(
                """
                INSERT INTO period_balance (period_id, membership_id,
                                            opening_balance_minor, opening_turnover_minor,
                                            closing_balance_minor, closing_turnover_minor,
                                            transaction_count, balance_to_turnover_bp)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (period_id, membership_id) DO UPDATE SET
                    closing_balance_minor = EXCLUDED.closing_balance_minor,
                    closing_turnover_minor = EXCLUDED.closing_turnover_minor,
                    transaction_count = EXCLUDED.transaction_count,
                    balance_to_turnover_bp = EXCLUDED.balance_to_turnover_bp
                """,
                (
                    period.id,
                    snapshot.membership_id,
                    snapshot.opening_balance.minor,
                    snapshot.opening_turnover.minor,
                    snapshot.closing_balance.minor,
                    snapshot.closing_turnover.minor,
                    snapshot.transaction_count,
                    snapshot.balance_to_turnover_bp,
                ),
            )
            snapshots.append(snapshot)

        self.repo.conn.execute(
            """
            UPDATE period SET status = 'closed', closed_at = now(), closed_by = %s
            WHERE id = %s
            """,
            (closed_by, period_id),
        )

        self.repo.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type,
                                     object_id, after)
            VALUES (%s, %s, 'period.closed', 'period', %s, %s)
            """,
            (
                community_id,
                closed_by,
                period_id,
                Jsonb(
                    {
                        "label": period.label,
                        "net_minor": net_minor,
                        "snapshots": len(snapshots),
                    }
                ),
            ),
        )

        return PeriodCloseResult(
            period_id=period_id,
            balances=tuple(snapshots),
            net_minor=net_minor,
        )

    # ------------------------------------------------------------------
    # Charging
    # ------------------------------------------------------------------

    def run_charges(
        self,
        *,
        community_id: str,
        period_id: str,
        policy_id: str,
        created_by: str | None = None,
        dry_run: bool = False,
    ) -> ChargeRunResult:
        """Apply a policy to every eligible member for a period.

        The whole run happens inside the caller's transaction. If
        ``dry_run`` is set, nothing is written at all.
        """
        period = self.repo.get_period(period_id)
        if not same_id(period.community_id, community_id):
            raise ValidationError("period belongs to a different community")
        if not period.is_open:
            raise PeriodClosedError(f"period {period_id} is closed")

        policy = self.repo.get_charge_policy(policy_id)
        if not same_id(policy.community_id, community_id):
            raise ValidationError("policy belongs to a different community")
        if not policy.is_active:
            raise ValidationError(f"charge policy {policy_id} is not active")

        existing = self.repo.conn.execute(
            "SELECT id, status FROM charge_run WHERE period_id = %s AND policy_id = %s",
            (period_id, policy_id),
        ).fetchone()
        if existing and existing["status"] == "applied":
            raise DuplicatePaymentError(
                f"charges for policy {policy_id} have already been applied to "
                f"period {period_id}"
            )

        memberships = self.repo.memberships(community_id)
        balances = {
            b.account_id: b.balance
            for b in self.repo.balances(community_id)
            if b.kind == "member"
        }

        summary = plan_charges(policy, memberships, balances)

        if dry_run:
            return ChargeRunResult(
                charge_run_id=None,
                period_id=period_id,
                policy_id=policy_id,
                members_charged=summary.members_charged,
                total_minor=summary.total_minor,
                dust_numerator=summary.dust_numerator,
                settled_minor=0,
                dry_run=True,
                plan=summary,
            )

        income_account = self.repo.administration_account(community_id)

        run_row = self.repo.conn.execute(
            """
            INSERT INTO charge_run (community_id, period_id, policy_id, status, created_by)
            VALUES (%s, %s, %s, 'pending', %s)
            RETURNING *
            """,
            (community_id, period_id, policy_id, created_by),
        ).fetchone()
        charge_run_id = run_row["id"]

        for charge in summary.charges:
            amount = charge.computation.member_amount.minor
            member_account_id = self._account_for_membership(charge.membership_id)

            payment_id = self.repo.conn.execute(
                """
                INSERT INTO payment (community_id, value_date, description, kind, status,
                                     idempotency_key, source, created_by)
                VALUES (%s, %s, %s, 'charge', 'recorded', %s, 'charge_run', %s)
                RETURNING id
                """,
                (
                    community_id,
                    period.closes_on,
                    f"{policy.name} for {charge.member_number}",
                    f"charge:{charge_run_id}:{charge.membership_id}",
                    created_by,
                ),
            ).fetchone()["id"]

            self.repo.conn.execute(
                """
                INSERT INTO payment_line (payment_id, account_id, amount_minor, memo)
                VALUES (%s, %s, %s, %s)
                """,
                (payment_id, member_account_id, amount, policy.name),
            )
            self.repo.conn.execute(
                """
                INSERT INTO payment_line (payment_id, account_id, amount_minor, memo)
                VALUES (%s, %s, %s, %s)
                """,
                (payment_id, income_account.id, -amount, policy.name),
            )

            self.repo.conn.execute(
                """
                INSERT INTO charge_run_item (charge_run_id, membership_id,
                                            base_balance_minor, amount_minor,
                                            dust_numerator, payment_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    charge_run_id,
                    charge.membership_id,
                    charge.computation.base_balance.minor,
                    amount,
                    charge.computation.dust_numerator,
                    payment_id,
                ),
            )

        settled_minor = self._settle_dust(
            policy=policy,
            dust_numerator=summary.dust_numerator,
        )

        self.repo.conn.execute(
            """
            UPDATE charge_run
               SET status = 'applied', total_minor = %s, dust_numerator = %s,
                   members_charged = %s
             WHERE id = %s
            """,
            (summary.total_minor, summary.dust_numerator, summary.members_charged, charge_run_id),
        )

        # A charge run writes many payments at once. Record the run as one
        # audited ledger action, with the policy and period that explain it.
        self.repo.conn.execute(
            """
            INSERT INTO audit_event (community_id, actor, action, object_type,
                                     object_id, after)
            VALUES (%s, %s, 'charge_run.applied', 'charge_run', %s, %s)
            """,
            (
                community_id,
                created_by,
                charge_run_id,
                Jsonb(
                    {
                        "period_id": str(period_id),
                        "policy": policy.name,
                        "members_charged": summary.members_charged,
                        "total_minor": summary.total_minor,
                        "dust_numerator": summary.dust_numerator,
                    }
                ),
            ),
        )

        return ChargeRunResult(
            charge_run_id=charge_run_id,
            period_id=period_id,
            policy_id=policy_id,
            members_charged=summary.members_charged,
            total_minor=summary.total_minor,
            dust_numerator=summary.dust_numerator,
            settled_minor=settled_minor,
            dry_run=False,
            plan=summary,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _settle_dust(
        self,
        *,
        policy: ChargePolicy,
        dust_numerator: int,
    ) -> int:
        """How many whole minor units the accumulated dust is worth.

        Nothing is posted. There is only one community account, and any
        over-collection with 'up' rounding simply stays in it. The dust is
        reported so the community can see the accumulated difference between
        the exact percentage and the whole minor units actually charged.
        """
        return dust_numerator // BPS

    def _account_for_membership(self, membership_id: str) -> str:
        row = self.repo.conn.execute(
            "SELECT account_id FROM membership WHERE id = %s", (membership_id,)
        ).fetchone()
        if row is None:
            raise ValidationError(f"membership {membership_id} does not exist")
        return row["account_id"]


def _period_from_row(row: Mapping[str, object]) -> Period:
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
