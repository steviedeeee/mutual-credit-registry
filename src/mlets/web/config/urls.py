"""Root URL configuration."""

from __future__ import annotations

from django.contrib import admin
from django.urls import include, path

from mlets.web.communities import views as community_views
from mlets.web.core import passkey_views
from mlets.web.listings import views as listing_views

from . import views

admin.site.site_header = "System Administration"
admin.site.site_title = "System Administration"
admin.site.index_title = "System Administration"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path(
        "login/passkey/options/",
        passkey_views.passkey_login_options,
        name="passkey-login-options",
    ),
    path(
        "login/passkey/verify/",
        passkey_views.passkey_login_verify,
        name="passkey-login-verify",
    ),
    path("recovery/<str:token>/", passkey_views.recovery, name="recovery"),
    path("logout/", views.logout_view, name="logout"),
    path("agreements/", include("mlets.web.core.urls")),
    path("members/", include("mlets.web.accounts.urls")),
    path("payments/", include("mlets.web.ledger.urls")),
    path("periods/", include("mlets.web.communities.urls")),
    path(
        "communities/",
        community_views.community_chooser,
        name="community-chooser",
    ),
    path(
        "communities/new/",
        community_views.community_create,
        name="community-create",
    ),
    path(
        "settings/",
        community_views.community_settings,
        name="community-settings",
    ),
    path(
        "settings/password/",
        community_views.PasswordChangeView.as_view(),
        name="password-change",
    ),
    path("settings/passkeys/", passkey_views.passkey_list, name="passkey-list"),
    path(
        "settings/passkeys/options/",
        passkey_views.passkey_options,
        name="passkey-options",
    ),
    path(
        "settings/passkeys/register/",
        passkey_views.passkey_register,
        name="passkey-register",
    ),
    path(
        "settings/passkeys/<uuid:credential_id>/delete/",
        passkey_views.passkey_delete,
        name="passkey-delete",
    ),
    path(
        "announcements/",
        listing_views.announcement_list,
        name="announcement-list",
    ),
    path("bulletin/", include("mlets.web.listings.urls")),
    path("", include("mlets.web.pwa.urls")),
]
