"""Pure ledger rules.

Everything here is a function of its arguments: no database, no framework.
The persistence layer calls these; the tests call them directly.

The invariant this module exists to protect:

    For every payment, sum(line.amount_minor) == 0.

Everything else in the system follows from it. If it holds, the community
nets to zero automatically, so the legacy system's manual end-of-period
"System Analysis" becomes a guarantee rather than an audit.
"""

from __future__ import annotations

from datetime import date

from .errors import (
    CommunityMismatchError,
    DuplicatePaymentError,
    IllFormedPaymentError,
    LedgerError,
    UnbalancedPaymentError,
    ValidationError,
)
from .models import Payment, PaymentKind, PaymentLine, PaymentStatus

#: A payment must move value between at least two distinct accounts.
MIN_LINES = 2


def total_minor(lines: tuple[PaymentLine, ...]) -> int:
    return sum(line.amount.minor for line in lines)


def same_id(left: object, right: object) -> bool:
    """Compare two identifiers that may be UUID objects or strings.

    psycopg hands back ``uuid.UUID`` instances while a web layer usually
    has strings. Comparing them directly always reports "different", so
    every id comparison in the domain goes through here.
    """
    if left is None or right is None:
        return left is right
    return str(left) == str(right)


def validate_payment(
    lines: tuple[PaymentLine, ...],
    *,
    community_id: str,
    line_communities: dict[str, str] | None = None,
) -> None:
    """Check a posting against every domain rule.

    Raises a subclass of :class:`LedgerError` on the first problem.
    """
    if len(lines) < MIN_LINES:
        raise IllFormedPaymentError(
            f"a payment needs at least {MIN_LINES} lines, got {len(lines)}"
        )

    if any(line.amount.minor == 0 for line in lines):
        raise IllFormedPaymentError("a payment line may not be zero")

    accounts = {line.account_id for line in lines}
    if len(accounts) < MIN_LINES:
        raise IllFormedPaymentError("a payment may not transfer to a single account")

    total = total_minor(lines)
    if total != 0:
        raise UnbalancedPaymentError(total)

    if line_communities:
        for line in lines:
            line_community = line_communities.get(line.account_id)
            if line_community is not None and not same_id(line_community, community_id):
                raise CommunityMismatchError(
                    f"account {line.account_id} belongs to community {line_community}, "
                    f"not {community_id}"
                )


def build_payment(
    *,
    community_id: str,
    value_date: date,
    lines: tuple[PaymentLine, ...],
    description: str = "",
    kind: PaymentKind = PaymentKind.TRADE,
    idempotency_key: str | None = None,
    reverses_id: str | None = None,
    source: str = "manual",
    created_by: str | None = None,
    line_communities: dict[str, str] | None = None,
) -> Payment:
    """Validate and construct a payment. Does not persist anything."""
    validate_payment(
        lines, community_id=community_id, line_communities=line_communities
    )
    if kind is PaymentKind.REVERSAL and reverses_id is None:
        raise ValidationError("a reversal payment must reference the payment it reverses")
    if kind is not PaymentKind.REVERSAL and reverses_id is not None:
        raise ValidationError("only a reversal payment may set reverses_id")
    return Payment(
        id="",  # assigned by the repository
        community_id=community_id,
        value_date=value_date,
        lines=lines,
        description=description,
        kind=kind,
        status=PaymentStatus.RECORDED,
        idempotency_key=idempotency_key,
        reverses_id=reverses_id,
        source=source,
        created_by=created_by,
    )


def build_reversal(
    original: Payment,
    *,
    community_id: str,
    value_date: date | None = None,
    description: str | None = None,
    created_by: str | None = None,
) -> Payment:
    """Build the payment that undoes ``original``.

    Corrections are reversals, never edits: nothing is ever deleted, so the
    history of the community stays reconstructable. This mirrors clause 5 of
    the member agreement, where the trustee may rescind a transaction.
    """
    if original.status is PaymentStatus.REVERSED:
        raise LedgerError(f"payment {original.id} has already been reversed")
    if original.status is PaymentStatus.VOID:
        raise LedgerError(f"payment {original.id} is void and cannot be reversed")

    reversed_lines = tuple(
        PaymentLine(
            account_id=line.account_id,
            amount=line.amount.__neg__(),
            memo=line.memo,
        )
        for line in original.lines
    )
    return build_payment(
        community_id=community_id,
        value_date=value_date or original.value_date,
        lines=reversed_lines,
        description=description or f"Reversal of {original.description or original.id}",
        kind=PaymentKind.REVERSAL,
        reverses_id=original.id,
        source="reversal",
        created_by=created_by,
    )


def net_balance_delta(lines: tuple[PaymentLine, ...]) -> dict[str, int]:
    """Net effect of a posting per account, in minor units."""
    delta: dict[str, int] = {}
    for line in lines:
        delta[line.account_id] = delta.get(line.account_id, 0) + line.amount.minor
    return delta


def assert_community_nets_to_zero(balances: dict[str, int]) -> None:
    """The 'System Analysis' check, as an assertion.

    Given the per-account balances of one community, their sum must be zero.
    """
    total = sum(balances.values())
    if total != 0:
        raise LedgerError(
            f"community does not net to zero: {total} minor units unaccounted for"
        )


def check_idempotency_key(key: str | None) -> None:
    """Reject keys that are empty or implausibly long."""
    if key is None:
        return
    if not key.strip():
        raise DuplicatePaymentError("idempotency key is empty")
    if len(key) > 200:
        raise ValidationError("idempotency key is too long")
