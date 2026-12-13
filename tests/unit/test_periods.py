"""Period-end charges: demurrage and the flat charge.

Demurrage is the negative interest charged on a *positive* balance: the member
pays, the community receives. There is no charge on a debt at all.
"""

from __future__ import annotations

from datetime import date

import pytest

from mlets.domain.charges import compute_charge
from mlets.domain.errors import ValidationError
from mlets.domain.models import ChargeKind, ChargePolicy, Membership, MembershipStatus
from mlets.domain.money import Money
from mlets.domain.periods import (
    balance_to_turnover_bp,
    build_period_balance,
    plan_charges,
    validate_period_window,
)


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


def membership(**kwargs) -> Membership:
    base = {
        "id": "m-1",
        "community_id": "c-1",
        "member_id": "person-1",
        "member_number": "A1",
        "account_id": "acct-1",
        "status": MembershipStatus.ACTIVE,
        "charges_apply": True,
    }
    base.update(kwargs)
    return Membership(**base)


def test_a_member_in_credit_pays_demurrage():
    summary = plan_charges(policy(), [membership()], {"acct-1": Money(10_000, scale=2)})

    assert summary.members_charged == 1
    assert summary.total_minor == 100  # 1% of 100.00
    assert summary.charges[0].computation.member_amount.minor == -100


def test_a_member_in_debt_is_not_charged():
    """There is no charge on a debt."""
    summary = plan_charges(policy(), [membership()], {"acct-1": Money(-10_000, scale=2)})

    assert summary.members_charged == 0
    assert summary.total_minor == 0


def test_a_member_in_debt_contributes_no_dust():
    summary = plan_charges(policy(), [membership()], {"acct-1": Money(-3, scale=2)})

    assert summary.members_charged == 0
    assert summary.dust_numerator == 0


def test_a_member_at_exactly_zero_is_not_charged():
    summary = plan_charges(policy(), [membership()], {"acct-1": Money(0, scale=2)})

    assert summary.members_charged == 0


def test_one_percent_per_month_is_the_usual_setting():
    """The manual's rate: 1% per month, charged on what a member is owed."""
    result = compute_charge(policy(rate_bps=100), Money(5_000, scale=2))
    assert result.member_amount.minor == -50  # 1% of 50.00


def test_a_member_who_has_opted_out_is_not_charged():
    summary = plan_charges(
        policy(), [membership(charges_apply=False)], {"acct-1": Money(10_000, scale=2)}
    )
    assert summary.members_charged == 0


def test_a_dormant_member_is_not_charged():
    summary = plan_charges(
        policy(),
        [membership(status=MembershipStatus.DORMANT)],
        {"acct-1": Money(10_000, scale=2)},
    )
    assert summary.members_charged == 0


def test_a_closed_membership_is_not_charged():
    summary = plan_charges(
        policy(),
        [membership(status=MembershipStatus.CLOSED, closed_on=date(2026, 1, 1))],
        {"acct-1": Money(10_000, scale=2)},
    )
    assert summary.members_charged == 0


def test_a_member_with_no_account_is_skipped():
    summary = plan_charges(policy(), [membership()], {})
    assert summary.members_charged == 0


def test_positive_only_selection_skips_members_in_debt():
    summary = plan_charges(
        policy(applies_to="positive_only"),
        [membership()],
        {"acct-1": Money(10_000, scale=2)},
    )
    assert summary.members_charged == 1


def test_dust_is_accumulated_across_the_whole_run():
    # Three members each in credit by 0.03, at 1%: the exact charge is
    # 0.0003 each, which floors to nothing but is not lost.
    members = [
        membership(id=f"m-{i}", member_number=f"A{i}", account_id=f"acct-{i}")
        for i in range(3)
    ]
    balances = {f"acct-{i}": Money(3, scale=2) for i in range(3)}

    summary = plan_charges(policy(), members, balances)

    assert summary.members_charged == 0
    assert summary.total_minor == 0
    # 1% of 0.03 is 0.0003 currency = 0.3 of a minor unit = 300/10000.
    assert summary.dust_numerator == 3 * 300


def test_dust_crosses_the_whole_minor_unit_boundary():
    members = [
        membership(id=f"m-{i}", member_number=f"A{i}", account_id=f"acct-{i}")
        for i in range(4)
    ]
    balances = {f"acct-{i}": Money(3, scale=2) for i in range(4)}

    summary = plan_charges(policy(), members, balances)

    assert summary.dust_numerator == 4 * 300
    assert summary.whole_dust_minor == 0


def test_rounding_down_never_charges_more_than_the_exact_amount():
    # The exact charge is 0.0005 currency, which is half a minor unit.
    down = compute_charge(policy(rounding="down"), Money(5, scale=2))
    assert down.member_amount.minor == 0
    assert down.dust_numerator == 500

    up = compute_charge(policy(rounding="up"), Money(5, scale=2))
    assert up.member_amount.minor == -1
    assert up.dust_numerator == 9500


def test_rounding_up_collects_at_least_the_exact_amount():
    result = compute_charge(policy(rounding="up"), Money(10_000, scale=2))
    assert result.member_amount.minor == -100
    assert result.dust_numerator == 0


def test_unknown_rounding_mode_is_refused():
    with pytest.raises(ValidationError):
        plan_charges(
            policy(rounding="sideways"), [membership()], {"acct-1": Money(100, scale=2)}
        )


def test_a_flat_charge_is_exact_and_applies_regardless_of_balance():
    flat = policy(kind=ChargeKind.FLAT_PER_PERIOD, flat_amount=Money(250, scale=2))

    in_credit = compute_charge(flat, Money(10_000, scale=2))
    assert in_credit.member_amount.minor == -250
    assert in_credit.dust_numerator == 0

    in_debt = compute_charge(flat, Money(-10_000, scale=2))
    assert in_debt.member_amount.minor == -250


def test_balance_to_turnover_ratio():
    # 50.00 balance on 100.00 turnover = 50%
    assert balance_to_turnover_bp(Money(5000, scale=2), Money(10000, scale=2)) == 5000
    # No turnover means the ratio is undefined, not zero.
    assert balance_to_turnover_bp(Money(5000, scale=2), Money(0, scale=2)) is None


def test_build_period_balance_captures_both_snapshots():
    from mlets.domain.models import Period

    period = Period(
        id="p-1",
        community_id="c-1",
        label="2026 Q1",
        opens_on=date(2026, 1, 1),
        closes_on=date(2026, 3, 31),
    )
    snapshot = build_period_balance(
        period=period,
        membership_id="m-1",
        opening_balance=Money(-1000, scale=2),
        opening_turnover=Money(5000, scale=2),
        closing_balance=Money(-2000, scale=2),
        closing_turnover=Money(8000, scale=2),
        transaction_count=12,
    )
    assert snapshot.opening_balance.minor == -1000
    assert snapshot.closing_balance.minor == -2000
    assert snapshot.transaction_count == 12
    assert snapshot.balance_to_turnover_bp == -2500


def test_a_period_cannot_close_before_it_opens():
    validate_period_window(date(2026, 1, 1), date(2026, 3, 31))
    with pytest.raises(ValidationError):
        validate_period_window(date(2026, 3, 31), date(2026, 1, 1))
