from __future__ import annotations

from django.urls import path

from . import api, views

urlpatterns = [
    path("app/", views.app_shell, name="pwa-shell"),
    path("app/manifest.webmanifest", views.manifest, name="pwa-manifest"),
    path("app/sw.js", views.service_worker, name="pwa-service-worker"),
    path("pay", views.pay_redirect, name="pwa-pay"),
    path("api/me", api.me, name="pwa-api-me"),
    path("api/me/", api.me),
    path("api/periods", api.periods, name="pwa-api-periods"),
    path("api/statement", api.statement, name="pwa-api-statement"),
    path("api/payments", api.payments, name="pwa-api-payments"),
    path("api/payments/", api.record_payment),
    path("api/members/<str:member_number>", api.lookup_member, name="pwa-api-member"),
    path("api/categories", api.categories, name="pwa-api-categories"),
    path("api/listings", api.listings, name="pwa-api-listings"),
    path("api/listings/", api.create_listing),
    path(
        "api/listings/<uuid:listing_id>",
        api.listing_detail,
        name="pwa-api-listing",
    ),
    path("api/announcements", api.announcements, name="pwa-api-announcements"),
    path("api/qr", api.qr, name="pwa-api-qr"),
]
