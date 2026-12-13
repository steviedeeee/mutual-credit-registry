"""Period-end charges: demurrage, interest, and rounding.

The legacy system charged a percentage of a member's balance at period end
and kept the leftover fraction in a per-member column called CHARGEFRACT,
because its scaled-decimal representation could not hold a charge that did
not divide evenly.

Here the leftover is a *dust numerator*, counted in units of 1/10000 of a
minor unit and accumulated once per charge run. It is **reported, not
posted**: the ledger has no second community account to receive it, and
posting a fraction would break the zero-sum guarantee. The ledger still nets
to exactly zero at every point in time.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .errors import ValidationError
from .models import ChargeKind, ChargePolicy
from .money import Money

#: Basis-point denominator. A rate of 10000 bps is 100%.
BPS = 10_000

#: The dust accumulator's denominator: dust is counted in 1/BPS of a minor unit.
DUST_DENOMINATOR = BPS


@dataclass(frozen=True, slots=True)
class ChargeComputation:
    """The result of applying a policy to one balance.

    Attributes:
        member_amount: signed change to the member's balance. Negative means
            the member is debited (charge or interest); positive means credited.
        dust_numerator: the fractional remainder left over, in units of
            1/DUST_DENOMINATOR of a minor unit.
        exact: the unrounded charge, for reporting.
        base_balance: the balance the charge was computed from.
    """

    member_amount: Money
    dust_numerator: int
    exact: Decimal
    base_balance: Money

    @property
    def is_charged(self) -> bool:
        return self.member_amount.minor != 0


@dataclass(frozen=True, slots=True)
class DustSettlement:
    """How much accumulated dust is worth in whole minor units, and the remainder."""

    amount: Money
    remaining_numerator: int


def policy_applies_to(policy: ChargePolicy, balance: Money) -> bool:
    """Does this policy select a member with this balance?

    Only two selections exist. A member who is not in credit is never charged
    demurrage, and there is no charge on a debt at all.
    """
    if policy.applies_to == "positive_only":
        return balance.minor > 0
    return True


def compute_charge(policy: ChargePolicy, balance: Money) -> ChargeComputation:
    """Apply ``policy`` to ``balance``.

    Demurrage is the negative interest charged on a positive balance: the
    member pays, the community receives. A member who is not in credit owes
    nothing, so the base is zero for them and no dust is contributed.

    All charge kinds debit the member.

    When the exact charge is not a whole number of minor units, the policy's
    ``rounding`` mode decides what happens to the fraction:

    ``down``  the member pays only whole minor units. The remainder becomes
              dust, which the community reports but does not collect.
    ``up``    the member is rounded up. The remainder becomes dust, which the
              community reports.

    Either way the ledger stays exactly balanced: the dust is never posted as
    a half amount, because there is no counterparty to post it against.
    """
    if not policy.is_active:
        raise ValidationError(f"charge policy {policy.id} is not active")

    if policy.kind is ChargeKind.FLAT_PER_PERIOD:
        if policy.flat_amount is None:
            raise ValidationError(f"flat policy {policy.id} has no amount")
        if policy.flat_amount.scale != balance.scale:
            raise ValidationError(
                f"flat policy {policy.id} scale {policy.flat_amount.scale} "
                f"does not match account scale {balance.scale}"
            )
        return ChargeComputation(
            member_amount=Money(-policy.flat_amount.minor, balance.scale),
            dust_numerator=0,
            exact=Decimal(policy.flat_amount.minor),
            base_balance=balance,
        )

    if policy.kind is not ChargeKind.DEMURRAGE:
        raise ValidationError(f"unsupported charge kind {policy.kind}")

    if policy.rate_bps < 0:
        raise ValidationError("rate_bps cannot be negative")

    # Demurrage is charged on a positive balance only. A member in debt is
    # not charged, and contributes no dust.
    base = max(balance.minor, 0)

    # exact = base * rate_bps / BPS  (in minor units, may be fractional)
    numerator = base * policy.rate_bps

    if policy.rounding == "up":
        # Ceiling division: the member pays at least the exact amount.
        charge = -(-numerator // BPS)
        dust = charge * BPS - numerator
    else:
        # Floor division: the member never pays more than the exact amount.
        charge = numerator // BPS
        dust = numerator - charge * BPS

    return ChargeComputation(
        member_amount=Money(-charge, balance.scale),
        dust_numerator=dust,
        exact=Decimal(numerator) / Decimal(BPS),
        base_balance=balance,
    )


def settle_dust(accumulated_numerator: int, scale: int = 2) -> DustSettlement:
    """Turn accumulated dust into whole minor units plus a remainder.

    This is a reporting calculation. Nothing is posted, either now or when
    the remainder reaches a whole minor unit: there is one community account,
    and the dust exists only to show the difference between the exact
    percentage and the whole units actually charged.
    """
    if accumulated_numerator < 0:
        raise ValidationError("dust accumulator cannot be negative")
    whole = accumulated_numerator // DUST_DENOMINATOR
    remaining = accumulated_numerator - whole * DUST_DENOMINATOR
    return DustSettlement(amount=Money(whole, scale), remaining_numerator=remaining)


def accumulate_dust(current: int, contribution: int) -> int:
    """Add one charge's remainder to the community's accumulator."""
    if contribution < 0:
        raise ValidationError("dust contribution cannot be negative")
    return current + contribution
