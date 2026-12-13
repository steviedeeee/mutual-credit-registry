"""Admin registrations.

The legacy program had no administration screens at all: it was a
record-and-print tool. Django's admin gives the administrator a working
back office for free, which is the main reason this stack was chosen.
"""

from __future__ import annotations

from django.contrib import admin

from mlets.web.core.audit import record_event
from mlets.web.core.db import query_one

from .models import Member, Membership

#: The statuses that end a membership's active life.
CLOSING_STATUSES = {"dormant", "expired", "closed"}


def member_balance(membership_id) -> int | None:
    """A member's current balance in minor units, or None if unknown."""
    row = query_one(
        "SELECT balance_minor FROM account_balance WHERE membership_id = %s",
        [membership_id],
    )
    return row["balance_minor"] if row else None


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ("member_number", "last_name", "first_name", "status", "joined_on")
    list_filter = ("status", "town", "region")
    search_fields = ("member_number", "first_name", "last_name", "email", "phone")
    ordering = ("last_name", "first_name")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = (
        "member_number",
        "member",
        "status",
        "role",
        "current_balance",
        "charges_apply",
        "opened_on",
        "expires_on",
    )
    list_filter = ("status", "role", "charges_apply")
    search_fields = ("member_number", "member__first_name", "member__last_name")
    autocomplete_fields = ("member",)
    readonly_fields = ("current_balance",)

    @admin.display(description="Balance")
    def current_balance(self, obj) -> str:
        """The member's balance, so it is visible while a status is changed."""
        if obj.pk is None:
            return "—"
        balance = member_balance(obj.id)
        if balance is None:
            return "—"
        sign = "-" if balance < 0 else ""
        magnitude = abs(balance)
        return f"{sign}{magnitude // 100}.{magnitude % 100:02d}"

    def save_model(self, request, obj, form, change) -> None:
        """Save the membership, audit a status change, and warn on a debt.

        The software does not block the closure. Clause 11 says a member
        should return a negative balance to zero at termination or dormancy,
        but the community has decided that resolving a debt is the
        administration's business, not the system's. So the debt stays on the
        account and the administrator is told.

        A status change is a consequential administrative act, so it is
        written to the audit log even when there is no debt. The balance at
        the time is part of the record, which is what makes "closed while
        owing 25.00" answerable later.
        """
        before = None
        if change and obj.pk:
            before = query_one(
                "SELECT status FROM membership WHERE id = %s",
                [obj.pk],
            )

        super().save_model(request, obj, form, change)

        balance = member_balance(obj.id) if change else None

        if before is not None and before["status"] != obj.status:
            record_event(
                community_id=obj.community,
                actor=getattr(request, "user", None),
                action="membership.status_changed",
                object_type="membership",
                object_id=obj.pk,
                before={"status": before["status"]},
                after={
                    "status": obj.status,
                    "closed_on": obj.closed_on,
                    "balance_minor": balance,
                },
            )

        if not change or obj.status not in CLOSING_STATUSES:
            return

        if balance is None or balance >= 0:
            return

        magnitude = abs(balance)
        self.message_user(
            request,
            f"This membership is being set to “{obj.status}” with a balance of "
            f"-{magnitude // 100}.{magnitude % 100:02d} still outstanding. "
            f"The debt remains on the account; it has not been written off. "
            f"Resolving it is for the administration to do.",
            level="warning",
        )
