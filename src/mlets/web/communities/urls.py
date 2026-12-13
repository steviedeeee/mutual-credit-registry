from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("", views.period_list, name="period-list"),
    path("open/", views.period_open, name="period-open"),
    path("<uuid:period_id>/", views.period_detail, name="period-detail"),
    path(
        "<uuid:period_id>/charge-preview/",
        views.period_charge_preview,
        name="charge-preview",
    ),
    path(
        "<uuid:period_id>/run-charges/",
        views.period_run_charges,
        name="run-charges",
    ),
    path(
        "<uuid:period_id>/send-statements/",
        views.period_send_statements,
        name="period-send-statements",
    ),
    path("<uuid:period_id>/close/", views.period_close, name="period-close"),
]

# The chooser and registration are global routes, not community routes.
