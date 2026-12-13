"""Ledger rules: balance, shape, reversal."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from mlets.domain.errors import (
    IllFormedPaymentError,
    LedgerError,
    UnbalancedPaymentError,
    ValidationError,
)
from mlets.domain.ledger import (
    assert_community_nets_to_zero,
    build_payment,
    build_reversal,
    net_balance_delta,
    total_minor,
    validate_payment,
)
from mlets.domain.models import PaymentKind, PaymentLine, PaymentStatus
from mlets.domain.money import Money

COMMUNITY = "c-1"


def line(account: str, minor: int) -> PaymentLine:
    return PaymentLine(account_id=account, amount=Money(minor, scale=2))


def test_a_balanced_payment_is_accepted():
    lines = (line("a", -500), line("b", 500))
    validate_payment(lines, community_id=COMMUNITY)
    assert total_minor(lines) == 0


def test_an_unbalanced_payment_is_rejected():
    lines = (line("a", -500), line("b", 400))
    with pytest.raises(UnbalancedPaymentError) as exc:
        validate_payment(lines, community_id=COMMUNITY)
    assert exc.value.total_minor == -100


def test_a_single_line_payment_is_rejected():
    with pytest.raises(IllFormedPaymentError):
        validate_payment((line("a", -500),), community_id=COMMUNITY)


def test_a_self_transfer_is_rejected():
    with pytest.raises(IllFormedPaymentError):
        validate_payment((line("a", -500), line("a", 500)), community_id=COMMUNITY)


def test_a_zero_line_is_rejected():
    with pytest.raises(IllFormedPaymentError):
        validate_payment((line("a", -500), line("b", 500), line("c", 0)), community_id=COMMUNITY)


def test_lines_must_belong_to_the_same_community():
    from mlets.domain.errors import CommunityMismatchError

    lines = (line("a", -500), line("b", 500))
    with pytest.raises(CommunityMismatchError):
        validate_payment(
            lines,
            community_id=COMMUNITY,
            line_communities={"a": COMMUNITY, "b": "some-other-community"},
        )


def test_build_payment_defaults_to_recorded():
    payment = build_payment(
        community_id=COMMUNITY,
        value_date=date(2026, 1, 1),
        lines=(line("a", -500), line("b", 500)),
        description="bread",
    )
    assert payment.status is PaymentStatus.RECORDED
    assert payment.kind is PaymentKind.TRADE
    assert payment.total.minor == 0


def test_reversal_must_reference_its_original():
    with pytest.raises(ValidationError):
        build_payment(
            community_id=COMMUNITY,
            value_date=date(2026, 1, 1),
            lines=(line("a", -500), line("b", 500)),
            kind=PaymentKind.REVERSAL,
        )


def test_non_reversal_may_not_set_reverses_id():
    with pytest.raises(ValidationError):
        build_payment(
            community_id=COMMUNITY,
            value_date=date(2026, 1, 1),
            lines=(line("a", -500), line("b", 500)),
            reverses_id="p-1",
        )


def test_reversal_negates_every_line():
    original = build_payment(
        community_id=COMMUNITY,
        value_date=date(2026, 1, 1),
        lines=(line("a", -500), line("b", 500)),
        description="bread",
    )
    original = dataclasses.replace(original, id="p-1")

    reversal = build_reversal(
        original, community_id=COMMUNITY, value_date=date(2026, 2, 1)
    )
    assert reversal.kind is PaymentKind.REVERSAL
    assert reversal.reverses_id == "p-1"
    assert total_minor(reversal.lines) == 0
    assert {ln.account_id: ln.amount.minor for ln in reversal.lines} == {"a": 500, "b": -500}


def test_reversal_and_original_cancel_out():
    original_lines = (line("a", -500), line("b", 500))
    original = build_payment(
        community_id=COMMUNITY,
        value_date=date(2026, 1, 1),
        lines=original_lines,
    )
    original = dataclasses.replace(original, id="p-1")
    reversal = build_reversal(original, community_id=COMMUNITY)

    before = net_balance_delta(original_lines)
    after = net_balance_delta(reversal.lines)
    net = {k: before.get(k, 0) + after.get(k, 0) for k in set(before) | set(after)}
    assert net == {"a": 0, "b": 0}


def test_community_must_net_to_zero():
    assert_community_nets_to_zero({"a": 500, "b": -500})
    with pytest.raises(LedgerError):
        assert_community_nets_to_zero({"a": 500, "b": -499})
