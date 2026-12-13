"""Transaction fee arithmetic.

A transaction fee is a percentage of the payment. A flat fee is a monthly
charge, not a transaction fee.
"""

from __future__ import annotations

import pytest

from mlets.domain.errors import ValidationError
from mlets.domain.fees import compute_transaction_fee
from mlets.domain.money import Money


def fee(amount_minor: int = 1000, **overrides) -> object:
    values = {
        "kind": "none",
        "rate_bps": 0,
        "payer_share_bps": 10_000,
        "receiver_share_bps": 0,
    }
    values.update(overrides)
    return compute_transaction_fee(Money(amount_minor, 2), **values)


def test_no_fee():
    result = fee(kind="none")
    assert result.total.minor == 0
    assert not result.is_charged


def test_a_percentage_fee_is_paid_by_the_payer():
    result = fee(kind="percent", rate_bps=100)
    assert result.total.minor == 10
    assert result.payer.minor == 10
    assert result.receiver.minor == 0


def test_a_percentage_fee_rounds_down():
    # 1% of 9.99 is 0.0999, so 9 minor units.
    result = fee(999, kind="percent", rate_bps=100)
    assert result.total.minor == 9


def test_the_fee_can_be_split_between_the_sides():
    result = fee(
        kind="percent",
        rate_bps=100,
        payer_share_bps=5_000,
        receiver_share_bps=5_000,
    )
    assert result.total.minor == 10
    assert result.payer.minor == 5
    assert result.receiver.minor == 5


def test_the_receiver_can_bear_the_whole_fee():
    result = fee(
        kind="percent",
        rate_bps=100,
        payer_share_bps=0,
        receiver_share_bps=10_000,
    )
    assert result.payer.minor == 0
    assert result.receiver.minor == 10


def test_the_fee_is_capped_below_the_payment():
    # A 200% fee on 10.00 is 20.00, capped at 9.99, so the receiver still
    # receives one minor unit after bearing the whole fee.
    result = fee(
        kind="percent",
        rate_bps=20_000,
        payer_share_bps=0,
        receiver_share_bps=10_000,
    )
    assert result.total.minor == 999
    assert result.receiver.minor == 999
    assert 1000 - result.receiver.minor == 1


def test_a_one_minor_unit_payment_cannot_carry_a_fee():
    result = fee(1, kind="percent", rate_bps=10_000)
    assert result.total.minor == 0


def test_shares_must_add_up_to_100_percent():
    with pytest.raises(ValidationError):
        fee(kind="percent", rate_bps=100, payer_share_bps=6_000, receiver_share_bps=5_000)


def test_a_negative_rate_is_refused():
    with pytest.raises(ValidationError):
        fee(kind="percent", rate_bps=-1)


def test_a_flat_fee_is_not_a_transaction_fee():
    with pytest.raises(ValidationError):
        fee(kind="flat")


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValidationError):
        fee(kind="mystery")
