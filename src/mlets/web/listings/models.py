"""The bulletin board: listings and announcements."""

from __future__ import annotations

import uuid
from datetime import date

from django.db import models

from mlets.web.accounts.models import Member


class ListingCategory(models.Model):
    """Legacy: the CATEGORY table."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=64)
    sort_order = models.IntegerField(default=0)

    class Meta:
        db_table = "listing_category"
        managed = False
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name


class Listing(models.Model):
    """An offer or a request. Legacy: the NOTICES table."""

    KIND = [("offer", "Offer"), ("request", "Request")]
    STATUS = [
        ("active", "Active"),
        ("archived", "Archived"),
        ("expired", "Expired"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    author = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="listings")
    category = models.ForeignKey(
        ListingCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="listings",
    )
    kind = models.CharField(max_length=16, choices=KIND)
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    published_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="active")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "listing"
        managed = False
        ordering = ["-published_on"]

    def __str__(self) -> str:
        return self.title


class Announcement(models.Model):
    """Community announcements.

    The 2004 architecture doc called for a noticeboard with announcements
    addressed to specific members; the legacy program never implemented it.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.UUIDField(db_column="community_id")
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    published_on = models.DateField(default=date.today)
    author = models.ForeignKey(
        Member,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="announcements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "announcement"
        managed = False
        ordering = ["-published_on"]

    def __str__(self) -> str:
        return self.title
