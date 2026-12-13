"""Admin registrations for logins and operational records."""

from __future__ import annotations

from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import BackupLog, LoginAttempt, PasskeyCredential, RecoveryToken, User
from .passkeys import issue_recovery_link


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """The login list, with the role and member it acts for."""

    list_display = ("username", "first_name", "last_name", "role", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_superuser", "is_active")
    actions = ("issue_recovery_link",)
    fieldsets = (
        *DjangoUserAdmin.fieldsets,
        (
            "Membership",
            {
                "fields": ("role", "member", "membership"),
                "description": (
                    "A login belongs to one membership. The membership's role "
                    "is authoritative; this field is the fallback for a login "
                    "that is not linked to a membership."
                ),
            },
        ),
    )

    @admin.action(description="Issue a one-time recovery link")
    def issue_recovery_link(self, request, queryset) -> None:
        """Show the link once; only its hash is stored."""
        for user in queryset:
            token = issue_recovery_link(user, actor=request.user)
            url = request.build_absolute_uri(f"/recovery/{token}/")
            self.message_user(
                request,
                f"Recovery link for {user.get_username()} (valid once): {url}",
                level=messages.WARNING,
            )


@admin.register(BackupLog)
class BackupLogAdmin(admin.ModelAdmin):
    list_display = ("started_at", "finished_at", "status", "size_bytes", "actor")
    list_filter = ("status",)
    readonly_fields = (
        "started_at",
        "finished_at",
        "path",
        "size_bytes",
        "status",
        "error",
        "actor",
        "override",
    )

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    list_display = ("at", "ip", "username", "succeeded")
    list_filter = ("succeeded",)
    search_fields = ("ip", "username")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False


@admin.register(PasskeyCredential)
class PasskeyCredentialAdmin(admin.ModelAdmin):
    list_display = ("user", "name", "created_at", "last_used_at", "backed_up")
    search_fields = ("user__username", "name")
    readonly_fields = (
        "user",
        "credential_id",
        "public_key",
        "sign_count",
        "transports",
        "name",
        "created_at",
        "last_used_at",
        "backed_up",
    )

    def has_add_permission(self, request) -> bool:
        return False


@admin.register(RecoveryToken)
class RecoveryTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at", "expires_at", "used_at", "created_by")
    list_filter = ("used_at",)
    readonly_fields = (
        "user",
        "token_hash",
        "created_at",
        "expires_at",
        "used_at",
        "created_by",
    )

    def has_add_permission(self, request) -> bool:
        return False
