"""The charge calculation itself: demurrage and the flat charge.

Demurrage is the negative interest charged on a positive balance. A member who
is in debt is not charged.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from mlets.domain.charges import compute_charge, policy_applies_to, settle_dust
from mlets.domain.errors import ValidationError
from mlets.domain.models import ChargeKind, ChargePolicy
from mlets.domain.money import Money


def policy(**kwargs) -> ChargePolicy:
    base = {
        "id": "p-1",
        "community_id": "c-1",
        "name": "Demurrage",
        "kind": ChargeKind.DEMURRAGE,
        "rate_bps": 100,  # 1% per month
        "applies_to": "all",
    }
    base.update(kwargs)
    return ChargePolicy(**base)


def test_demurrage_is_charged_on_a_positive_balance():
    result = compute_charge(policy(), Money(10_000, scale=2))

    assert result.member_amount.minor == -100  # 1% of 100.00
    assert result.exact == Decimal(100)
    assert result.dust_numerator == 0


def test_demurrage_is_not_charged_on_a_debt():
    result = compute_charge(policy(), Money(-10_000, scale=2))

    assert result.member_amount.minor == 0
    assert result.exact == Decimal(0)
    assert result.dust_numerator == 0


def test_demurrage_is_not_charged_at_exactly_zero():
    assert compute_charge(policy(), Money(0, scale=2)).member_amount.minor == 0


def test_fractional_demurrage_leaves_dust_not_a_loss():
    # 1% of 0.05 is 0.0005 currency, which is 0.05 of a minor unit.
    result = compute_charge(policy(), Money(5, scale=2))

    assert result.member_amount.minor == 0
    # 0.05 of a minor unit, counted in 1/10000 of a minor unit.
    assert result.dust_numerator == 500
    assert result.exact == Decimal("0.05")


def test_dust_is_accumulated_across_the_whole_run():
    total = 0
    for _ in range(100):
        total += 500
    settlement = settle_dust(total, scale=2)
    # 100 x 0.0005 currency = 5 minor units exactly
    assert settlement.amount.minor == 5
    assert settlement.remaining_numerator == 0


def test_dust_settles_into_whole_minor_units():
    settlement = settle_dust(9999, scale=2)
    assert settlement.amount.minor == 0
    assert settlement.remaining_numerator == 9999

    settlement = settle_dust(settlement.remaining_numerator + 1, scale=2)
    assert settlement.amount.minor == 1
    assert settlement.remaining_numerator == 0


def test_rounding_down_never_charges_more_than_the_exact_amount():
    # The exact charge is 0.0005 currency, which is half a minor unit.
    down = compute_charge(policy(rounding="down"), Money(5, scale=2))
    assert down.member_amount.minor == 0
    assert down.dust_numerator == 500

    # Rounded up, the member pays a whole minor unit: 0.95 too much.
    up = compute_charge(policy(rounding="up"), Money(5, scale=2))
    assert up.member_amount.minor == -1
    assert up.dust_numerator == 9500


def test_rounding_up_collects_at_least_the_exact_amount():
    result = compute_charge(policy(rounding="up"), Money(10_000, scale=2))
    assert result.member_amount.minor == -100
    assert result.dust_numerator == 0


def test_flat_charge_is_exact_and_leaves_no_dust():
    result = compute_charge(
        policy(kind=ChargeKind.FLAT_PER_PERIOD, flat_amount=Money(250, scale=2)),
        Money(10_000, scale=2),
    )
    assert result.member_amount.minor == -250
    assert result.dust_numerator == 0


def test_flat_charge_requires_an_amount():
    with pytest.raises(ValidationError):
        compute_charge(policy(kind=ChargeKind.FLAT_PER_PERIOD), Money(0, scale=2))


def test_flat_charge_scale_must_match():
    with pytest.raises(ValidationError):
        compute_charge(
            policy(kind=ChargeKind.FLAT_PER_PERIOD, flat_amount=Money(250, scale=3)),
            Money(0, scale=2),
        )


def test_policy_selection_by_balance_sign():
    p = policy(applies_to="positive_only")
    assert policy_applies_to(p, Money(100, scale=2))
    assert not policy_applies_to(p, Money(-100, scale=2))
    assert not policy_applies_to(p, Money(0, scale=2))

    p = policy(applies_to="all")
    assert policy_applies_to(p, Money(-100, scale=2))
    assert policy_applies_to(p, Money(0, scale=2))


def test_inactive_policy_is_refused():
    with pytest.raises(ValidationError):
        compute_charge(policy(is_active=False), Money(100, scale=2))


def test_negative_rate_is_refused():
    with pytest.raises(ValidationError):
        compute_charge(policy(rate_bps=-1), Money(100, scale=2))


def test_charging_never_creates_currency():
    """A charge only moves value; it never mints any."""
    balance = Money(12_345, scale=2)
    result = compute_charge(policy(rate_bps=150), balance)

    assert result.member_amount.minor < 0
    assert abs(result.member_amount.minor) <= balance.minor
    assert result.dust_numerator >= 0
    assert result.dust_numerator < 10_000
