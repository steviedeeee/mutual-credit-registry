from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("", views.member_list, name="member-list"),
    path("<uuid:membership_id>/", views.member_detail, name="member-detail"),
    path(
        "<uuid:membership_id>/statement/",
        views.member_statement,
        name="member-statement",
    ),
    path(
        "<uuid:membership_id>/certificate/",
        views.member_certificate,
        name="member-certificate",
    ),
    path("<uuid:membership_id>/role/", views.member_role, name="member-role"),
    path("<uuid:membership_id>/balance/", views.member_balance, name="member-balance"),
]
