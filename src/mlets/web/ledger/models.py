"""Ledger models: accounts, payments, payment lines, acknowledgements."""

from __future__ import annotations

import uuid

from django.db import models


class LedgerAccount(models.Model):
    """A ledger account. One per membership, plus the community's own."""

    KIND = [
        ("member", "Member"),
        ("system", "System"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    kind = models.CharField(max_length=16, choices=KIND)
    name = models.CharField(max_length=255)
    # Plain UUID to avoid a circular dependency with accounts.Membership.
    membership = models.UUIDField(db_column="membership_id", null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ledger_account"
        managed = False
        ordering = ["kind", "name"]

    def __str__(self) -> str:
        return self.name


class Payment(models.Model):
    """A recorded trade, charge, adjustment or reversal."""

    KIND = [
        ("trade", "Trade"),
        ("charge", "Charge"),
        ("adjustment", "Adjustment"),
        ("opening", "Opening balance"),
        ("reversal", "Reversal"),
    ]
    STATUS = [
        ("recorded", "Recorded"),
        ("acknowledged", "Acknowledged"),
        ("disputed", "Disputed"),
        ("reversed", "Reversed"),
        ("void", "Void"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    value_date = models.DateField()
    posted_at = models.DateTimeField()
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=16, choices=KIND)
    status = models.CharField(max_length=16, choices=STATUS, default="recorded")
    idempotency_key = models.CharField(max_length=200, blank=True, null=True)
    reverses = models.UUIDField(db_column="reverses_id", null=True, blank=True)
    reverses_amount_minor = models.BigIntegerField(null=True, blank=True)
    source = models.CharField(max_length=32, default="manual")
    created_by = models.CharField(max_length=150, blank=True, null=True)
    trustee_requested = models.BooleanField(default=False)
    trustee_requested_at = models.DateTimeField(null=True, blank=True)
    trustee_requested_by = models.CharField(max_length=150, blank=True, null=True)
    trustee_request_note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment"
        managed = False
        ordering = ["-value_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.value_date} {self.description or self.kind}"

    @property
    def is_trade(self) -> bool:
        return self.kind == "trade"


class PaymentLine(models.Model):
    """One leg of a double-entry posting."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, related_name="lines"
    )
    account = models.ForeignKey(
        LedgerAccount, on_delete=models.PROTECT, related_name="lines"
    )
    amount_minor = models.BigIntegerField()
    memo = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_line"
        managed = False
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.account.name} {self.amount_minor}"


class Acknowledgement(models.Model):
    """The payee confirms receipt of a payment."""

    OUTCOME = [("acknowledged", "Acknowledged"), ("disputed", "Disputed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, related_name="acknowledgements"
    )
    acknowledged_by = models.UUIDField(null=True, blank=True)
    acknowledged_at = models.DateTimeField()
    method = models.CharField(max_length=16, default="online")
    outcome = models.CharField(max_length=16, choices=OUTCOME)
    note = models.TextField(blank=True)

    class Meta:
        db_table = "acknowledgement"
        managed = False
        ordering = ["-acknowledged_at"]

    def __str__(self) -> str:
        return f"{self.payment_id} {self.outcome}"
