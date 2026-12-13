"""Members and memberships.

These map onto the domain tables created by ``db/schema.sql``. The models are
``managed = False``: Django never creates or alters these tables, so the
schema has exactly one definition, shared with the framework-free domain
tests and the psycopg persistence layer.
"""

from __future__ import annotations

import uuid

from django.db import models


class Member(models.Model):
    """A person. Legacy: the ORIGINS table."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member_number = models.CharField(max_length=64, unique=True)
    first_name = models.CharField(max_length=255, blank=True)
    last_name = models.CharField(max_length=255, blank=True)
    display_name = models.CharField(max_length=255, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=64, blank=True, null=True)
    alt_phone = models.CharField(max_length=64, blank=True, null=True)
    address_line1 = models.CharField(max_length=255, blank=True, null=True)
    address_line2 = models.CharField(max_length=255, blank=True, null=True)
    town = models.CharField(max_length=255, blank=True, null=True)
    postcode = models.CharField(max_length=32, blank=True, null=True)
    region = models.CharField(max_length=32, blank=True, null=True)
    photo_url = models.CharField(max_length=512, blank=True, null=True)
    status = models.CharField(
        max_length=16,
        choices=[("active", "Active"), ("dormant", "Dormant"), ("expired", "Expired")],
        default="active",
    )
    joined_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "member"
        managed = False
        ordering = ["last_name", "first_name"]

    def __str__(self) -> str:
        name = " ".join(p for p in (self.first_name, self.last_name) if p).strip()
        return name or self.display_name or self.member_number

    @property
    def full_name(self) -> str:
        return str(self)


class Membership(models.Model):
    """A member's participation in a community. Legacy: the LEDGERS join row."""

    STATUS = [
        ("active", "Active"),
        ("dormant", "Dormant"),
        ("expired", "Expired"),
        ("closed", "Closed"),
    ]
    ROLES = [
        ("member", "Member"),
        ("recorder", "Transaction recorder"),
        ("accountant", "Accountant"),
        ("trustee", "Trustee"),
        ("administrator", "Administrator"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    member = models.ForeignKey(
        Member, on_delete=models.PROTECT, related_name="memberships"
    )
    member_number = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATUS, default="active")
    # The role this login holds in this community. A superuser is global.
    role = models.CharField(max_length=20, choices=ROLES, default="member")
    charges_apply = models.BooleanField(default=True)
    # A plain UUID rather than a ForeignKey: ledger_account and membership
    # reference each other, and Django cannot model a circular dependency.
    # The database enforces the real foreign keys.
    account = models.UUIDField(db_column="account_id")
    opened_on = models.DateField(null=True, blank=True)
    closed_on = models.DateField(null=True, blank=True)
    # The calendar membership year, set by the database when omitted.
    expires_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "membership"
        managed = False
        ordering = ["member_number"]

    def __str__(self) -> str:
        return self.member_number
