from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("", views.payment_list, name="payment-list"),
    path("new/", views.payment_new, name="payment-new"),
    path("balance-lookup/", views.member_balance_lookup, name="balance-lookup"),
    path("<uuid:payment_id>/", views.payment_detail, name="payment-detail"),
    path("<uuid:payment_id>/reverse/", views.payment_reverse, name="payment-reverse"),
    path(
        "<uuid:payment_id>/trustee-request/",
        views.payment_trustee_request,
        name="payment-trustee-request",
    ),
    path(
        "<uuid:payment_id>/acknowledge/",
        views.payment_acknowledge,
        name="payment-acknowledge",
    ),
]
