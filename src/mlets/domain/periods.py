"""Period end: opening a period, planning charges, closing a period.

Pure calculation, no I/O. The orchestration that reads balances and writes
payments lives in :mod:`mlets.infra.charge_run`.

The legacy system charged a percentage at period end and stored the leftover
fraction per member in a column called CHARGEFRACT, because its scaled-decimal
representation could not hold a charge that did not divide evenly. Here the
remainder is aggregated across the whole run and tracked once, in a single
integer, instead of being smeared across every member's row.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from .charges import BPS, ChargeComputation, compute_charge, policy_applies_to
from .errors import ValidationError
from .models import ChargePolicy, Membership, MembershipStatus, Period, PeriodBalance
from .money import Money

#: How a charge that is not a whole number of minor units is resolved.
#:
#: ``down``  - the member is charged the whole minor units only. They are never
#:             charged more than the policy's exact percentage. The community
#:             collects marginally less; the shortfall is reported as dust.
#: ``up``    - the member is rounded up. The surplus is reported as dust, not
#:             posted: there is one community account, so it simply stays in it.
ROUNDING_DOWN = "down"
ROUNDING_UP = "up"
ROUNDING_MODES = (ROUNDING_DOWN, ROUNDING_UP)


@dataclass(frozen=True, slots=True)
class ChargePlan:
    """A single member's charge, worked out but not yet posted."""

    membership_id: str
    member_number: str
    computation: ChargeComputation


@dataclass(frozen=True, slots=True)
class ChargePlanSummary:
    """The whole run, worked out but not yet posted."""

    charges: tuple[ChargePlan, ...]
    total_minor: int
    dust_numerator: int

    @property
    def members_charged(self) -> int:
        return len(self.charges)

    @property
    def total(self) -> Money:
        return Money(self.total_minor, scale=2)

    @property
    def whole_dust_minor(self) -> int:
        """How many whole minor units the accumulated dust is worth."""
        return self.dust_numerator // BPS


def plan_charges(
    policy: ChargePolicy,
    memberships: Sequence[Membership],
    balances: Mapping[str, Money],
) -> ChargePlanSummary:
    """Work out what each member owes, without posting anything.

    A membership is charged when all of the following hold:

    * it is active and has not been closed
    * ``charges_apply`` is set (the member opted into being charged)
    * the policy selects it (``applies_to`` versus the sign of its balance)
    * the computed charge is non-zero
    """
    if policy.rounding not in ROUNDING_MODES:
        raise ValidationError(f"unknown rounding mode {policy.rounding!r}")

    charges: list[ChargePlan] = []
    total_minor = 0
    dust_numerator = 0

    for membership in memberships:
        if membership.status is not MembershipStatus.ACTIVE:
            continue
        if not membership.charges_apply:
            continue

        balance = balances.get(membership.account_id)
        if balance is None:
            # No balance means no account yet: nothing to charge.
            continue
        if not policy_applies_to(policy, balance):
            continue

        computation = compute_charge(policy, balance)
        if not computation.is_charged:
            # A zero charge still contributes dust. That dust is what makes
            # the aggregate worth carrying forward, so record it even though
            # there is no payment to post.
            dust_numerator += computation.dust_numerator
            continue

        charges.append(
            ChargePlan(
                membership_id=membership.id,
                member_number=membership.member_number,
                computation=computation,
            )
        )
        total_minor += abs(computation.member_amount.minor)
        dust_numerator += computation.dust_numerator

    return ChargePlanSummary(
        charges=tuple(charges),
        total_minor=total_minor,
        dust_numerator=dust_numerator,
    )


def balance_to_turnover_bp(balance: Money, turnover: Money) -> int | None:
    """The legacy ORATIO/CRATIO: balance relative to turnover, in basis points.

    This is the ratio LETS communities use to judge whether an account is
    trading enough to cover the balance it holds. Undefined when there has
    been no turnover at all.
    """
    if turnover.minor == 0:
        return None
    return round(balance.minor * BPS / turnover.minor)


def build_period_balance(
    *,
    period: Period,
    membership_id: str,
    opening_balance: Money,
    opening_turnover: Money,
    closing_balance: Money,
    closing_turnover: Money,
    transaction_count: int,
) -> PeriodBalance:
    """Assemble one membership's snapshot for a period."""
    return PeriodBalance(
        period_id=period.id,
        membership_id=membership_id,
        opening_balance=opening_balance,
        opening_turnover=opening_turnover,
        closing_balance=closing_balance,
        closing_turnover=closing_turnover,
        transaction_count=transaction_count,
        balance_to_turnover_bp=balance_to_turnover_bp(closing_balance, closing_turnover),
    )


def validate_period_window(opens_on: date, closes_on: date) -> None:
    if closes_on < opens_on:
        raise ValidationError("a period cannot close before it opens")
