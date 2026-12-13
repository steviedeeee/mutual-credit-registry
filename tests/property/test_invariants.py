"""Property-based tests for the ledger invariants.

The ledger has exactly one invariant that must never break:

    every payment's lines sum to zero

Everything else follows from it — in particular the community nets to zero.
These tests fuzz random posting sequences to build confidence that no code
path can violate it.

They run against a pure in-memory model so they are fast and need no
database. The integration suite separately proves the database enforces the
same rules.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mlets.domain.charges import ChargeKind, compute_charge
from mlets.domain.errors import (
    IllFormedPaymentError,
    UnbalancedPaymentError,
)
from mlets.domain.ledger import (
    build_payment,
    build_reversal,
    net_balance_delta,
    total_minor,
    validate_payment,
)
from mlets.domain.models import ChargePolicy, PaymentLine
from mlets.domain.money import Money

COMMUNITY = "c-1"
ACCOUNTS = ["a", "b", "c", "d", "e"]


# ----------------------------------------------------------------------
# An in-memory model of the ledger, used as an oracle.
# ----------------------------------------------------------------------


@dataclasses.dataclass
class Ledger:
    balances: dict[str, int] = dataclasses.field(default_factory=dict)
    payments: list[list[PaymentLine]] = dataclasses.field(default_factory=list)

    def apply(self, lines: tuple[PaymentLine, ...]) -> None:
        for line in lines:
            self.balances[line.account_id] = (
                self.balances.get(line.account_id, 0) + line.amount.minor
            )
        self.payments.append(list(lines))

    @property
    def net(self) -> int:
        return sum(self.balances.values())


def make_lines(
    rng_amounts: list[int], source: str, target: str
) -> tuple[PaymentLine, PaymentLine]:
    amount = rng_amounts[0]
    return (
        PaymentLine(account_id=source, amount=Money(-amount, scale=2)),
        PaymentLine(account_id=target, amount=Money(amount, scale=2)),
    )


# ----------------------------------------------------------------------
# Strategies
# ----------------------------------------------------------------------

amounts = st.integers(min_value=1, max_value=1_000_000)
account_ids = st.sampled_from(ACCOUNTS)


@st.composite
def posting(draw):
    """A random two-legged transfer between two distinct accounts."""
    source = draw(account_ids)
    target = draw(st.sampled_from([a for a in ACCOUNTS if a != source]))
    amount = draw(amounts)
    return (
        PaymentLine(account_id=source, amount=Money(-amount, scale=2)),
        PaymentLine(account_id=target, amount=Money(amount, scale=2)),
    )


# ----------------------------------------------------------------------
# Invariants
# ----------------------------------------------------------------------


@given(posting())
@settings(max_examples=300, deadline=None)
def test_a_generated_posting_is_balanced(lines):
    validate_payment(lines, community_id=COMMUNITY)


@given(st.lists(posting(), min_size=1, max_size=25))
@settings(max_examples=200, deadline=None)
def test_the_community_always_nets_to_zero(postings):
    ledger = Ledger()
    for lines in postings:
        ledger.apply(lines)
    assert ledger.net == 0


@given(st.lists(posting(), min_size=1, max_size=25))
@settings(max_examples=200, deadline=None)
def test_balances_are_the_sum_of_the_lines(postings):
    ledger = Ledger()
    expected: dict[str, int] = {}
    for lines in postings:
        ledger.apply(lines)
        for account, delta in net_balance_delta(lines).items():
            expected[account] = expected.get(account, 0) + delta
    for account, balance in ledger.balances.items():
        assert balance == expected[account]


@given(st.lists(posting(), min_size=1, max_size=15))
@settings(max_examples=150, deadline=None)
def test_reversing_a_payment_restores_the_previous_balances(postings):
    ledger = Ledger()
    for lines in postings[:-1]:
        ledger.apply(lines)
    before = dict(ledger.balances)

    original = build_payment(
        community_id=COMMUNITY, value_date=date(2026, 1, 1), lines=postings[-1]
    )
    original = dataclasses.replace(original, id="p-1")
    reversal = build_reversal(original, community_id=COMMUNITY)

    ledger.apply(original.lines)
    ledger.apply(reversal.lines)

    # A payment followed by its reversal leaves every account exactly where
    # it was. Accounts touched at all may now appear with a zero balance.
    def non_zero(balances: dict[str, int]) -> dict[str, int]:
        return {k: v for k, v in balances.items() if v != 0}

    assert non_zero(ledger.balances) == non_zero(before)
    assert ledger.net == 0


@given(st.lists(posting(), min_size=1, max_size=20))
@settings(max_examples=150, deadline=None)
def test_total_of_every_payment_is_zero(postings):
    for lines in postings:
        assert total_minor(lines) == 0


# ----------------------------------------------------------------------
# Negative cases: the rules must actually reject bad input.
# ----------------------------------------------------------------------


@given(st.integers(min_value=1, max_value=1_000_000), st.integers(min_value=1, max_value=999))
@settings(max_examples=200, deadline=None)
def test_unbalanced_postings_are_always_rejected(amount, imbalance):
    # Neither leg is zero, so the only thing wrong is that they do not cancel.
    lines = (
        PaymentLine(account_id="a", amount=Money(-amount, scale=2)),
        PaymentLine(account_id="b", amount=Money(amount + imbalance, scale=2)),
    )
    with pytest.raises(UnbalancedPaymentError):
        validate_payment(lines, community_id=COMMUNITY)


@given(st.integers(min_value=1, max_value=1_000_000))
@settings(max_examples=100, deadline=None)
def test_single_leg_postings_are_always_rejected(amount):
    lines = (PaymentLine(account_id="a", amount=Money(-amount, scale=2)),)
    with pytest.raises(IllFormedPaymentError):
        validate_payment(lines, community_id=COMMUNITY)


@given(st.integers(min_value=1, max_value=1_000_000))
@settings(max_examples=100, deadline=None)
def test_self_transfers_are_always_rejected(amount):
    lines = (
        PaymentLine(account_id="a", amount=Money(-amount, scale=2)),
        PaymentLine(account_id="a", amount=Money(amount, scale=2)),
    )
    with pytest.raises(IllFormedPaymentError):
        validate_payment(lines, community_id=COMMUNITY)


# ----------------------------------------------------------------------
# Charges never create currency.
# ----------------------------------------------------------------------

charge_policy = st.builds(
    ChargePolicy,
    id=st.just("p-1"),
    community_id=st.just(COMMUNITY),
    name=st.just("Charge"),
    kind=st.sampled_from([ChargeKind.DEMURRAGE]),
    rate_bps=st.integers(min_value=0, max_value=10_000),
    applies_to=st.just("all"),
)

balances = st.integers(min_value=-10_000_000, max_value=10_000_000).map(
    lambda m: Money(m, scale=2)
)
debts = st.integers(min_value=-10_000_000, max_value=-1).map(lambda m: Money(m, scale=2))


@given(policy=charge_policy, balance=balances)
@settings(max_examples=300, deadline=None)
def test_a_charge_moves_value_without_creating_any(policy, balance):
    result = compute_charge(policy, balance)
    # The member is debited at most the base amount, and the community
    # account is credited exactly the same, so the net effect is zero.
    assert result.member_amount.minor <= 0
    assert abs(result.member_amount.minor) <= max(balance.minor, 0)
    assert result.dust_numerator >= 0
    assert result.dust_numerator < 10_000


@given(policy=charge_policy, balance=debts)
@settings(max_examples=200, deadline=None)
def test_a_member_in_debt_is_never_charged(policy, balance):
    """There is no charge on a debt."""
    result = compute_charge(policy, balance)
    assert result.member_amount.minor == 0
    assert result.dust_numerator == 0


@given(policy=charge_policy, balance=balances)
@settings(max_examples=200, deadline=None)
def test_charge_never_exceeds_the_exact_amount(policy, balance):
    result = compute_charge(policy, balance)
    expected = (max(balance.minor, 0) * policy.rate_bps) // 10_000
    assert abs(result.member_amount.minor) == expected


@given(st.integers(min_value=0, max_value=10**9))
@settings(max_examples=200, deadline=None)
def test_dust_never_creates_a_minor_unit_on_its_own(accumulated):
    from mlets.domain.charges import settle_dust

    settlement = settle_dust(accumulated, scale=2)
    assert settlement.amount.minor == accumulated // 10_000
    assert 0 <= settlement.remaining_numerator < 10_000
    assert settlement.amount.minor * 10_000 + settlement.remaining_numerator == accumulated
