"""Admin registrations for the ledger."""

from __future__ import annotations

from django.contrib import admin

from .models import Acknowledgement, LedgerAccount, Payment, PaymentLine


class PaymentLineInline(admin.TabularInline):
    model = PaymentLine
    extra = 0
    can_delete = False
    readonly_fields = ("account", "amount_minor", "memo")
    max_num = 0

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "value_date",
        "kind",
        "status",
        "description",
        "community",
        "created_by",
    )
    list_filter = ("kind", "status", "value_date", "source")
    search_fields = ("description", "created_by")
    date_hierarchy = "value_date"
    inlines = [PaymentLineInline]
    readonly_fields = ("posted_at", "created_at")


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "community", "is_active")
    list_filter = ("kind", "is_active")
    search_fields = ("name",)


@admin.register(Acknowledgement)
class AcknowledgementAdmin(admin.ModelAdmin):
    list_display = ("payment", "outcome", "method", "acknowledged_at")
    list_filter = ("outcome", "method")
