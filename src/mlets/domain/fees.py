"""Transaction fees on member-to-member payments.

A transaction fee is a **percentage** of the payment, taken when the payment is
recorded, not at period end. It is a third leg to Administration Account #1,
split between the payer and the receiver according to the community's policy.

A *flat* fee is not a transaction fee. It belongs to the monthly run, where it
is charged once per period before demurrage.

The fee is always smaller than the payment. Capping it one minor unit below
the amount keeps the receiver's line positive: a receiver who bears the whole
fee still receives one minor unit rather than a zero line, and can never be
pushed into debt by the fee.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import ValidationError
from .money import Money

#: Basis-point denominator. 10 000 bps is 100%.
BPS = 10_000


@dataclass(frozen=True, slots=True)
class TransactionFee:
    """The fee on one payment, split between the two sides."""

    total: Money
    payer: Money
    receiver: Money

    @property
    def is_charged(self) -> bool:
        return self.total.minor > 0


def compute_transaction_fee(
    amount: Money,
    *,
    kind: str,
    rate_bps: int = 0,
    payer_share_bps: int = BPS,
    receiver_share_bps: int = 0,
) -> TransactionFee:
    """Work out the fee on a payment of ``amount``.

    ``kind`` is ``none`` or ``percent``. The percentage is rounded down, so the
    member is never charged more than the stated percentage.

    The fee is capped at ``amount - 1`` minor unit. That makes it strictly
    smaller than the payment and leaves the receiver at least one minor unit
    even when that side bears the whole fee.
    """
    if amount.minor <= 0:
        raise ValidationError("a transaction fee needs a positive payment amount")
    if payer_share_bps + receiver_share_bps != BPS:
        raise ValidationError("the payer and receiver shares must add up to 100%")
    if not 0 <= payer_share_bps <= BPS or not 0 <= receiver_share_bps <= BPS:
        raise ValidationError("a fee share must be between 0% and 100%")
    if rate_bps < 0:
        raise ValidationError("a transaction fee cannot be negative")

    if kind == "none":
        fee = 0
    elif kind == "percent":
        fee = amount.minor * rate_bps // BPS
    else:
        raise ValidationError(f"unknown transaction fee kind {kind!r}")

    # Strictly smaller than the payment, and the receiver's line stays at
    # least one minor unit.
    fee = min(fee, max(amount.minor - 1, 0))

    payer = fee * payer_share_bps // BPS
    receiver = fee - payer
    scale = amount.scale
    return TransactionFee(
        total=Money(fee, scale),
        payer=Money(payer, scale),
        receiver=Money(receiver, scale),
    )
