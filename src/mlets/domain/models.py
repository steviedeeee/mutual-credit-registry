"""Domain entities.

Plain dataclasses with no framework dependencies and no I/O. These are the
shapes the web layer, the importer and the reporting layer all agree on.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from .money import Money


class AccountKind(StrEnum):
    """Legacy had no concept of a ledger account at all."""

    MEMBER = "member"        # a member's trading account in a community
    SYSTEM = "system"        # the community's own accounts


class PaymentKind(StrEnum):
    """Replaces the legacy 2-character ACKTYPE magic strings (NT/TA/TC)."""

    TRADE = "trade"              # a normal member-to-member trade
    CHARGE = "charge"            # period-end demurrage / interest
    ADJUSTMENT = "adjustment"    # trustee or accountant correction
    OPENING = "opening"          # opening balance of a membership
    REVERSAL = "reversal"        # reversal of an earlier payment


class PaymentStatus(StrEnum):
    """Replaces the legacy stack/history split (JOURNAL vs JOUHIST)."""

    RECORDED = "recorded"        # posted, awaiting acknowledgement
    ACKNOWLEDGED = "acknowledged"  # the payee confirmed it
    DISPUTED = "disputed"        # the payee disputed it
    REVERSED = "reversed"        # a reversing payment exists
    VOID = "void"                # never entered the ledger


class MembershipStatus(StrEnum):
    ACTIVE = "active"
    DORMANT = "dormant"
    EXPIRED = "expired"
    CLOSED = "closed"


class ChargeKind(StrEnum):
    """The kinds of internal-currency charge the community may levy.

    There is no charge on a debt. A member who is in credit pays demurrage —
    the negative interest charged on a positive balance — and that is normally
    the only charge a community levies. It is commonly set at 1% per month.
    """

    DEMURRAGE = "demurrage"
    FLAT_PER_PERIOD = "flat_per_period"


class AcknowledgementOutcome(StrEnum):
    ACKNOWLEDGED = "acknowledged"
    DISPUTED = "disputed"


#: The community's own account. The 2002 manual calls it "The Administration
#: Account #1"; internal currency fees are credited here.
ADMINISTRATION_ACCOUNT_NAME = "Administration Account #1"


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True, slots=True)
class Community:
    """A currency system. Legacy: NETWORKS."""

    id: str
    slug: str
    name: str
    unit_name: str
    decimal_scale: int = 2
    status: str = "active"
    balance_visibility: str = "community"
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    # Administration settings: the system's own address.
    address_line1: str | None = None
    address_line2: str | None = None
    town: str | None = None
    postcode: str | None = None
    region: str | None = None
    # Transaction fee, taken at the time of a member-to-member payment.
    transaction_fee_kind: str = "none"
    transaction_fee_rate_bps: int = 0
    transaction_fee_payer_share_bps: int = 5000
    transaction_fee_receiver_share_bps: int = 5000
    # The monthly run: a flat fee first, then demurrage on the balance it leaves.
    monthly_flat_fee_policy_id: str | None = None
    monthly_charge_policy_id: str | None = None
    # The community's own account: Administration Account #1, where internal
    # currency fees are credited.
    administration_account_id: str | None = None

    @property
    def has_transaction_fee(self) -> bool:
        return self.transaction_fee_kind != "none"

    def money(self, minor: int) -> Money:
        return Money(minor, self.decimal_scale)


@dataclass(frozen=True, slots=True)
class Member:
    """A person. Legacy: ORIGINS."""

    id: str
    member_number: str
    first_name: str = ""
    last_name: str = ""
    display_name: str | None = None
    email: str | None = None
    phone: str | None = None
    alt_phone: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    town: str | None = None
    postcode: str | None = None
    region: str | None = None
    photo_url: str | None = None
    status: str = "active"
    joined_on: date | None = None

    @property
    def full_name(self) -> str:
        name = " ".join(p for p in (self.first_name, self.last_name) if p).strip()
        return name or self.display_name or self.member_number


@dataclass(frozen=True, slots=True)
class Membership:
    """A Member's participation in a Community. Legacy: the LEDGERS join row."""

    id: str
    community_id: str
    member_id: str
    member_number: str
    account_id: str
    status: MembershipStatus = MembershipStatus.ACTIVE
    charges_apply: bool = True
    opened_on: date | None = None
    closed_on: date | None = None
    # The calendar membership year: 31 December of the join year, or of the
    # following year for a December join. Set by the database when omitted.
    expires_on: date | None = None
    # The role this login holds in this community: member, recorder,
    # accountant, trustee or administrator.
    role: str = "member"

    @property
    def is_transactionable(self) -> bool:
        return self.status is MembershipStatus.ACTIVE and self.closed_on is None


@dataclass(frozen=True, slots=True)
class LedgerAccount:
    id: str
    community_id: str
    kind: AccountKind
    name: str
    membership_id: str | None = None
    is_active: bool = True


@dataclass(frozen=True, slots=True)
class AccountBalance:
    """A derived balance. Never stored as a counter."""

    account_id: str
    community_id: str
    kind: AccountKind
    name: str
    membership_id: str | None
    balance: Money
    turnover: Money
    transaction_count: int


@dataclass(frozen=True, slots=True)
class PaymentLine:
    """One leg of a double-entry posting."""

    account_id: str
    amount: Money
    memo: str = ""


@dataclass(frozen=True, slots=True)
class Payment:
    """A recorded trade / charge / adjustment / reversal.

    The legacy system kept unposted payments in JOURNAL and posted ones in
    JOUHIST, with no link between the two tables beyond a file copy.
    Here there is one table and a status.
    """

    id: str
    community_id: str
    value_date: date
    lines: tuple[PaymentLine, ...]
    description: str = ""
    kind: PaymentKind = PaymentKind.TRADE
    status: PaymentStatus = PaymentStatus.RECORDED
    idempotency_key: str | None = None
    reverses_id: str | None = None
    source: str = "manual"
    created_by: str | None = None
    posted_at: str | None = None
    # Clause 13: the trustee has directed that repayment be sought.
    trustee_requested: bool = False
    trustee_requested_at: str | None = None
    trustee_requested_by: str | None = None
    trustee_request_note: str = ""

    @property
    def total(self) -> Money:
        if not self.lines:
            return Money.zero(self.lines[0].amount.scale if self.lines else 2)
        return Money(sum(line.amount.minor for line in self.lines), self.lines[0].amount.scale)

    def line_for(self, account_id: str) -> PaymentLine | None:
        for line in self.lines:
            if line.account_id == account_id:
                return line
        return None


@dataclass(frozen=True, slots=True)
class Acknowledgement:
    """The payee confirms receipt of a payment.

    Legacy ACKSTACK/ACKHIST held a parallel copy of the amount and
    description; this attaches to the payment instead, so the two can never
    disagree.
    """

    id: str
    payment_id: str
    acknowledged_by: str | None
    acknowledged_at: str
    method: str = "online"
    outcome: AcknowledgementOutcome = AcknowledgementOutcome.ACKNOWLEDGED
    note: str = ""


@dataclass(frozen=True, slots=True)
class Period:
    """A period-end cycle. Legacy: SETUP.CLOSE_DATE / CLOSE_STATUS."""

    id: str
    community_id: str
    label: str
    opens_on: date
    closes_on: date
    status: str = "open"
    closed_at: str | None = None
    closed_by: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status == "open"


@dataclass(frozen=True, slots=True)
class PeriodBalance:
    """A period snapshot for one membership."""

    period_id: str
    membership_id: str
    opening_balance: Money
    opening_turnover: Money
    closing_balance: Money
    closing_turnover: Money
    transaction_count: int = 0
    balance_to_turnover_bp: int | None = None


@dataclass(frozen=True, slots=True)
class ChargePolicy:
    """Demurrage / interest rules applied at period end."""

    id: str
    community_id: str
    name: str
    kind: ChargeKind
    rate_bps: int = 0
    flat_amount: Money | None = None
    applies_to: str = "all"
    is_active: bool = True
    # 'down' = never charge a member more than the exact percentage.
    # 'up'   = round up; the surplus is reported as dust on the charge run.
    rounding: str = "down"


@dataclass(frozen=True, slots=True)
class Listing:
    """A bulletin-board offer or request. Legacy: NOTICES."""

    id: str
    community_id: str
    author_id: str
    kind: str
    title: str
    body: str = ""
    category_id: str | None = None
    published_on: date | None = None
    expires_on: date | None = None
    status: str = "active"


@dataclass(frozen=True, slots=True)
class ListingCategory:
    id: str
    community_id: str
    name: str
    slug: str
    sort_order: int = 0


@dataclass(frozen=True, slots=True)
class Announcement:
    """The 2004 architecture doc's noticeboard announcements. Never implemented."""

    id: str
    community_id: str
    title: str
    body: str = ""
    published_on: date | None = None
    author_id: str | None = None


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """An append-only record of a state change."""

    community_id: str | None
    actor: str | None
    action: str
    object_type: str
    object_id: str | None
    before: dict | None = None
    after: dict | None = None
    at: str | None = None
    id: int | None = None
