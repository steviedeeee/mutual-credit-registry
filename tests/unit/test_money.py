"""Money: exact arithmetic, explicit rounding, no surprises."""

from __future__ import annotations

import pytest

from mlets.domain.errors import MoneyError
from mlets.domain.money import Money, Rounding


def test_minor_units_are_exact():
    assert Money(1234, scale=2).minor == 1234
    assert str(Money(1234, scale=2)) == "12.34"
    assert str(Money(-5, scale=2)) == "-0.05"
    assert str(Money(5, scale=2)) == "0.05"
    assert str(Money(1234, scale=0)) == "1234"


def test_no_float_contamination():
    # 0.1 + 0.2 != 0.3 in binary floating point; in minor units it is exact.
    a = Money.from_decimal("0.1")
    b = Money.from_decimal("0.2")
    assert a.minor == 10
    assert b.minor == 20
    assert (a + b).minor == 30
    assert str(a + b) == "0.30"


def test_addition_requires_matching_scale():
    with pytest.raises(MoneyError):
        Money(100, scale=2) + Money(100, scale=3)


def test_negation_and_subtraction():
    assert (-Money(500, scale=2)).minor == -500
    assert (Money(500, scale=2) - Money(200, scale=2)).minor == 300


@pytest.mark.parametrize(
    ("text", "expected_minor"),
    [
        ("12.34", 1234),
        ("12", 1200),
        ("0.05", 5),
        ("-0.05", -5),
        ("1,234.56", 123456),
        ("  7.00  ", 700),
    ],
)
def test_parsing_user_input(text, expected_minor):
    assert Money.parse(text).minor == expected_minor


def test_parsing_rejects_garbage():
    for bad in ["", "   ", "abc", "1.2.3", "12; DROP TABLE member"]:
        with pytest.raises(MoneyError):
            Money.parse(bad)


@pytest.mark.parametrize(
    ("rounding", "expected"),
    [
        (Rounding.HALF_UP, 13),
        (Rounding.HALF_EVEN, 12),
        (Rounding.DOWN, 12),
        (Rounding.FLOOR, 12),
    ],
)
def test_rounding_is_explicit_and_configurable(rounding, expected):
    amount = Money.from_decimal("0.125", rounding=rounding)
    assert amount.minor == expected


def test_round_trip_through_decimal():
    original = Money(-98765, scale=3)
    assert Money.from_decimal(original.to_decimal(), scale=3) == original


def test_scale_is_bounded():
    with pytest.raises(MoneyError):
        Money(1, scale=7)
    with pytest.raises(MoneyError):
        Money(1, scale=-1)


def test_non_int_minor_is_rejected():
    with pytest.raises(MoneyError):
        Money(1.5, scale=2)  # type: ignore[arg-type]
    with pytest.raises(MoneyError):
        Money(True, scale=2)  # type: ignore[arg-type]
