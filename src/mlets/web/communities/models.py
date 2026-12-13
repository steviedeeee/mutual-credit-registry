"""Community, periods, and charge policies."""

from __future__ import annotations

import uuid

from django.db import models


class Community(models.Model):
    """A currency system. Legacy: the NETWORKS table."""

    VISIBILITY = [
        ("community", "Every member"),
        ("members_only", "Members only"),
        ("private", "The member and administrators only"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    unit_name = models.CharField(max_length=64)
    decimal_scale = models.SmallIntegerField(
        default=2, choices=[(2, "2 decimal places")]
    )
    status = models.CharField(max_length=16, default="active")
    balance_visibility = models.CharField(
        max_length=16, choices=VISIBILITY, default="community"
    )
    contact_name = models.CharField(max_length=255, blank=True, null=True)
    contact_email = models.EmailField(blank=True, null=True)
    contact_phone = models.CharField(max_length=64, blank=True, null=True)
    address_line1 = models.CharField(max_length=255, blank=True, null=True)
    address_line2 = models.CharField(max_length=255, blank=True, null=True)
    town = models.CharField(max_length=255, blank=True, null=True)
    postcode = models.CharField(max_length=32, blank=True, null=True)
    region = models.CharField(max_length=32, blank=True, null=True)
    transaction_fee_kind = models.CharField(
        max_length=8,
        choices=[("none", "None"), ("flat", "Flat amount"), ("percent", "Percentage")],
        default="none",
    )
    transaction_fee_rate_bps = models.IntegerField(default=0)
    transaction_fee_payer_share_bps = models.IntegerField(default=5000)
    transaction_fee_receiver_share_bps = models.IntegerField(default=5000)
    monthly_flat_fee_policy_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "community"
        managed = False
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Period(models.Model):
    """A period-end cycle. Legacy: SETUP.CLOSE_DATE / CLOSE_STATUS."""

    STATUS = [
        ("open", "Open"),
        ("closing", "Closing"),
        ("closed", "Closed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    label = models.CharField(max_length=64)
    opens_on = models.DateField()
    closes_on = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS, default="open")
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.CharField(max_length=150, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "period"
        managed = False
        ordering = ["-opens_on"]

    def __str__(self) -> str:
        return f"{self.label} ({self.status})"

    @property
    def is_open(self) -> bool:
        return self.status == "open"


class ChargePolicy(models.Model):
    """Demurrage / interest rules applied at period end."""

    KIND = [
        ("demurrage", "Demurrage — negative interest on positive balances"),
        ("flat_per_period", "Flat charge per period"),
    ]
    APPLIES_TO = [
        ("all", "All members"),
        ("positive_only", "Members in credit only"),
    ]
    ROUNDING = [
        ("down", "Down (never charge more than the exact amount)"),
        ("up", "Up (round up and move the surplus to the reserve)"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=32, choices=KIND)
    rate_bps = models.IntegerField(default=0)
    flat_amount_minor = models.BigIntegerField(default=0)
    applies_to = models.CharField(max_length=16, choices=APPLIES_TO, default="all")
    rounding = models.CharField(max_length=8, choices=ROUNDING, default="down")
    is_active = models.BooleanField(default=True)
    active_from = models.DateField(null=True, blank=True)
    active_to = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "charge_policy"
        managed = False
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def rate_percent(self) -> float:
        return self.rate_bps / 100


class ChargeRun(models.Model):
    """One execution of a policy over a period."""

    STATUS = [
        ("pending", "Pending"),
        ("applied", "Applied"),
        ("failed", "Failed"),
        ("reverted", "Reverted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="charge_runs")
    policy = models.ForeignKey(
        ChargePolicy, on_delete=models.PROTECT, related_name="charge_runs"
    )
    run_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=STATUS, default="pending")
    total_minor = models.BigIntegerField(default=0)
    dust_numerator = models.IntegerField(default=0)
    members_charged = models.IntegerField(default=0)
    created_by = models.CharField(max_length=150, blank=True, null=True)

    class Meta:
        db_table = "charge_run"
        managed = False
        ordering = ["-run_at"]

    def __str__(self) -> str:
        return f"{self.policy.name} ({self.status})"
