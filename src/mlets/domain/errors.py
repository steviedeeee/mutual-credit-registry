"""Domain-level errors.

These are transport-agnostic on purpose: whichever web stack is chosen maps
them onto its own error responses.
"""

from __future__ import annotations


class MletsError(Exception):
    """Base class for every error the domain raises."""


class ValidationError(MletsError):
    """Input failed a domain rule before anything was persisted."""


class MoneyError(ValidationError):
    """Amount is malformed, out of range, or mixes scales."""


class LedgerError(MletsError):
    """A posting violates a ledger invariant."""


class UnbalancedPaymentError(LedgerError):
    """The lines of a payment do not sum to zero."""

    def __init__(self, total_minor: int) -> None:
        super().__init__(f"payment is unbalanced by {total_minor} minor units")
        self.total_minor = total_minor


class IllFormedPaymentError(LedgerError):
    """A payment has too few lines, or transfers to a single account."""


class CommunityMismatchError(LedgerError):
    """A line's account belongs to a different community than its payment."""


class DuplicatePaymentError(LedgerError):
    """The idempotency key has already been used for this community."""


class AccountInactiveError(LedgerError):
    """The account is closed, dormant, or otherwise cannot be transacted."""


class UnknownAccountError(LedgerError):
    """The referenced account does not exist."""


class PeriodClosedError(LedgerError):
    """The period is closed and no longer accepts postings."""


class NotFoundError(MletsError):
    """A referenced object does not exist."""
