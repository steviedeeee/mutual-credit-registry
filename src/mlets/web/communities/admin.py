"""Admin registrations for communities, periods and charge policies."""

from __future__ import annotations

from django.contrib import admin

from mlets.web.core.audit import record_event
from mlets.web.core.db import query_one

from .models import ChargePolicy, ChargeRun, Community, Period


@admin.register(Community)
class CommunityAdmin(admin.ModelAdmin):
    list_display = ("name", "unit_name", "slug", "decimal_scale", "status")
    list_filter = ("status", "decimal_scale")
    search_fields = ("name", "slug", "unit_name")


@admin.register(Period)
class PeriodAdmin(admin.ModelAdmin):
    """Read-only: periods are opened and closed by the period-end service.

    Editing the status here would bypass the snapshots and the zero-sum check,
    which is exactly what closing a period must not do.
    """

    list_display = ("label", "opens_on", "closes_on", "status", "closed_at")
    list_filter = ("status",)
    search_fields = ("label",)

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_view_permission(self, request, obj=None) -> bool:
        return True


@admin.register(ChargePolicy)
class ChargePolicyAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "rate_bps", "applies_to", "rounding", "is_active")
    list_filter = ("kind", "applies_to", "rounding", "is_active")
    search_fields = ("name",)

    def save_model(self, request, obj, form, change) -> None:
        """Save the policy and record the change.

        A charge policy decides what every member pays at period end, so a
        change to it is consequential enough to be attributable.
        """
        before = None
        if change and obj.pk:
            before = query_one("SELECT * FROM charge_policy WHERE id = %s", [obj.pk])

        super().save_model(request, obj, form, change)

        after = query_one("SELECT * FROM charge_policy WHERE id = %s", [obj.pk])
        record_event(
            community_id=obj.community,
            actor=getattr(request, "user", None),
            action="charge_policy.updated" if change else "charge_policy.created",
            object_type="charge_policy",
            object_id=obj.pk,
            before=dict(before) if before else None,
            after=dict(after) if after else None,
        )


@admin.register(ChargeRun)
class ChargeRunAdmin(admin.ModelAdmin):
    list_display = (
        "policy",
        "period",
        "status",
        "members_charged",
        "total_minor",
        "run_at",
    )
    list_filter = ("status",)
